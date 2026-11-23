"""数据库映射v2的来源、缺失、冲突、分母和v1兼容回归。"""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from apps.auto_weekly.analysis.mapping import validate_mapping
from apps.auto_weekly.analysis.metrics import calculate, load_mapping
from apps.auto_weekly.analysis.model_input import build_metric_catalog
from apps.auto_weekly.reporting.results import mapping_summary

MAPPING = Path('apps/auto_weekly/resources/metric_mapping.json')


class MappingV2Test(unittest.TestCase):
    def setUp(self):
        self.mapping = json.loads(MAPPING.read_text())
        self.data = {'calls': [dict(call_id=str(i),call_category='car_sales' if i<5 else 'internal',duration=10,start_time='2026-10-27T09:00:00',analyze_status=2) for i in range(1,6)], 'tags': [], 'details': []}

    def ready(self, feature, source, rules):
        spec = self.mapping['features'][feature]
        spec.update(status='ready', selected_source=source, rules=[dict(value=a,output=b) for a,b in rules])

    def test_default_has_three_sources_and_no_guessed_rules(self):
        mapping, digest = load_mapping(MAPPING)
        self.assertEqual(len(digest),64)
        self.assertEqual(set(mapping['features']),{'intent','appointment','business_valid'})
        self.assertNotIn('"confirmed"', json.dumps(mapping))
        summary = mapping_summary(mapping,digest)
        self.assertEqual(len(summary['pending_features']),3)
        result = calculate(self.data,mapping)
        self.assertEqual(result['sample_metrics']['status'],'pending_mapping')
        self.assertTrue(all(not v['by_category'] for v in result['database_metrics'].values()))
        _, unavailable, diagnostics = build_metric_catalog(result,summary)
        self.assertEqual(diagnostics['missing_definitions'],[])
        self.assertTrue(any(e['path']=='/database_metrics/intent' for e in unavailable))

    def test_exact_raw_intent_dedup_conflict_and_judged_denominator(self):
        self.ready('intent','detail_intent_1',[('强','强'),('弱','弱')])
        rows = [('1','强'),('1','强'),('2','弱'),('2','强'),('3','新原值'),('4',''),('5','弱')]
        self.data['details']=[dict(call_id=c,type=1,label_name='客户意向',text_result=v) for c,v in rows]
        # 同名type=2不参与，也不从摘要提取。
        self.data['details'] += [dict(call_id='1',type=2,label_name='客户意向',text_result='弱'),dict(call_id='4',type=1,label_name='摘要',text_result='强')]
        result=calculate(self.data,self.mapping)
        row=result['database_metrics']['intent']['by_category'][0]
        self.assertEqual((row['all_calls'],row['judged_calls'],row['conflict_calls'],row['unknown_calls']),(4,1,1,3))
        self.assertEqual(row['coverage_percent'],25)
        self.assertEqual(row['values'],[dict(value='强',calls=1,percent=100)])
        catalog, _, diagnostics=build_metric_catalog(result,mapping_summary(self.mapping,'x'))
        self.assertEqual(diagnostics['missing_definitions'],[])
        ref=catalog['M/database_metrics/intent/by_category/0/values/0/percent']
        self.assertEqual(ref['fraction']['denominator'],1)
        self.assertEqual(ref['value'],100)

    def test_no_appointment_formula_and_no_zero_for_unjudged(self):
        self.ready('appointment','tag_agree',[('是',True),('否',False)])
        # 仅为模拟明确字段含义已核对后的精确规则，不是默认真实映射。
        self.data['tags']=[dict(call_id='1',tag_name='客户是否同意到店看车',tag_value='是'),dict(call_id='2',tag_name='客户是否同意到店看车',tag_value='否'),dict(call_id='3',tag_name='客户到店预约时间',tag_value='周二')]
        result=calculate(self.data,self.mapping)
        rows=result['database_metrics']['appointment']['by_category']
        self.assertEqual(rows[0]['judged_calls'],2)
        self.assertEqual(rows[0]['coverage_percent'],50)
        self.assertEqual(rows[1]['denominator'],0)
        self.assertEqual(rows[1]['values'],[])
        self.assertEqual(result['sample_metrics']['status'],'pending_mapping')

    def test_invalid_contracts_rejected(self):
        mutations=[lambda m:m['features']['intent'].update(confirmed=True),lambda m:m.update(denominator='all_calls'),lambda m:m['features']['intent'].update(status='ready'),lambda m:m['features']['intent']['sources'][0].update(sql='other.sql'),lambda m:m['features']['intent'].update(rules=[dict(value='强',output='high')])]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                mapping=copy.deepcopy(self.mapping);mutate(mapping)
                with self.assertRaises(ValueError):validate_mapping(mapping)
        self.ready('intent','detail_intent_1',[('强','high')])
        with self.assertRaises(ValueError):validate_mapping(self.mapping)

    def test_empty_scope_and_legacy_file_readable(self):
        result=calculate({'calls':[],'tags':[],'details':[]},self.mapping)
        self.assertEqual(result['all_calls'],0)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'mapping.json';path.write_text('{"version":1,"features":{}}')
            mapping,_=load_mapping(path)
            self.assertEqual(mapping['version'],1)
            self.assertEqual(calculate(self.data,mapping)['all_calls'],5)

    def test_valid_call_requires_explicit_database_field_and_typed_values(self):
        self.ready('business_valid','tag_valid_call',[('有效',True),('无效',False)])
        self.data['tags']=[dict(call_id='1',tag_name='是否有效通话',tag_value='有效'),dict(call_id='2',tag_name='是否有效通话',tag_value='无效')]
        rows=calculate(self.data,self.mapping)['database_metrics']['business_valid']['by_category']
        self.assertEqual(rows[0]['judged_calls'],2)
        self.assertEqual(rows[0]['unknown_calls'],2)
        self.assertEqual({v['percent'] for v in rows[0]['values']},{50})
        self.mapping['features']['business_valid']['sources'][0].update(source='call',name='call_category',field='call_category',table='call_record_analyze_result',sql='calls/records.sql')
        with self.assertRaises(ValueError):validate_mapping(self.mapping)

    def test_duplicate_rules_and_summary_source_and_bad_detail_type_rejected(self):
        self.ready('intent','detail_intent_1',[('强','强'),('强','强')])
        with self.assertRaises(ValueError):validate_mapping(self.mapping)
        spec=self.mapping['features']['intent']
        spec['rules']=spec['rules'][:1]
        spec['sources'][0]['type']=3
        with self.assertRaises(ValueError):validate_mapping(self.mapping)
        spec['sources'][0]['type']=1
        spec['sources'][0]['name']='摘要'
        with self.assertRaises(ValueError):validate_mapping(self.mapping)
