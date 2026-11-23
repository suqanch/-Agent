"""SQL查询计划及聚合结果映射。无网络访问，不用案例重算总体。"""
import json
import re
from pathlib import Path

from data_policy import normalize_statistics

ROOT = Path(__file__).resolve().parents[1]

def read(p):
    return json.loads(p.read_text(encoding='utf-8'))

def write(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')

def literal(v):
    if v is None: return 'NULL'
    if type(v) is int: return str(v)
    return "CONVERT(X'" + str(v).encode().hex() + "' USING utf8mb4)"

def rows(run, key):
    return [json.loads(line) for p in sorted((run/'raw'/key).glob('part-*.jsonl'))
            for line in p.read_text(encoding='utf-8').splitlines() if line.strip()]

def add_query(run, state, key, template=None, **extra):
    if any(q['key']==key for q in state['queries']): return
    params = dict(state['scope'], **extra)
    sql=(ROOT/'sql/online'/((template or key)+'.sql')).read_text()
    def bind(m):
        name=m[1]; value=params[name]
        return ', '.join(literal(v) for v in value) if isinstance(value,list) else literal(value)
    sql=re.sub(r'%\((\w+)\)s', bind, sql)
    (run/'queries'/f'{key}.sql').write_text(sql,encoding='utf-8')
    (run/'raw'/key).mkdir(parents=True,exist_ok=True)
    state['queries'].append(dict(key=key,kind='statistics',template=template or key))

def add_initial_statistics(run):
    state=read(run/'manifest.json')
    for q in read(ROOT/'runtime/resources/sql_catalog.json'):
        if q['default'] and q['section'] not in ('4.2','4.3') and q['key']!='1_2_2':
            add_query(run,state,q['key'])
    # This count is explicitly the online business pool, independent of duration bands.
    # Template is maintained in the package, never generated from model output.
    add_query(run,state,'business_pool')
    state['expanded']=False
    write(run/'manifest.json',state)

def expand_queries(run):
    state=read(run/'manifest.json')
    for key in ('4_1_1','1_2_1'):
        if not list((run/'raw'/key).glob('part-*.jsonl')): raise ValueError('请先取数: '+key)
    routes=read(ROOT/'runtime/resources/topic_routes.json')
    excluded=set(routes['统计用途']['不参与统计与抽样'])
    names=sorted({r['label_name'] for r in rows(run,'4_1_1')} - excluded)
    distribution=[n for n in names if n in routes['统计用途']['分布统计']]
    # Empty IN must never produce invalid SQL or an unrestricted query.
    add_query(run,state,'4_2_1',tag_names=distribution or [None])
    add_query(run,state,'4_3_1',tag_names=names or [None])
    tenants=rows(run,'1_2_1')
    add_query(run,state,'1_2_2',tenant_id=tenants[0]['tenant_id'] if tenants else None)
    state['expanded']=True
    state['status']='collecting'
    write(run/'manifest.json',state)

def require_collected(run,state):
    if not state.get('expanded'): raise ValueError('请先执行 expand-queries 并完成第二轮取数')
    missing=[q['key'] for q in state['queries'] if not list((run/'raw'/q['key']).glob('part-*.jsonl'))]
    if missing: raise ValueError('尚未交付查询结果: '+', '.join(missing))
    for q in state['queries']: rows(run,q['key'])  # Parse all before producing inputs.

def ratio(n,d): return n/d if n is not None and d else None

def sql_statistics(run,state,routes):
    allrows=normalize_statistics({q['key']:rows(run,q['key']) for q in state['queries'] if q['kind']=='statistics'})
    def first(k): return next(iter(allrows.get(k,[])),{})
    main=first('2_2_1'); total=first('2_1_1').get('total_call_count'); answered=main.get('answered_count')
    business=first('business_pool').get('business_calls'); seconds=main.get('total_seconds')
    counts=[total,answered,business]; invalid=any(a is not None and b is not None and b>a for a,b in zip(counts,counts[1:]))
    adjacent=[None if invalid else ratio(counts[i+1],counts[i]) for i in (0,1)]
    tiers={r['intentLevel']:r['cnt'] for r in allrows.get('3_1_1',[])}
    customers={'customerCount':first('2_3_1').get('customer_count'),'employeeCount':first('1_2_2').get('emp_count')}
    if not allrows.get('1_2_1'): customers['employeeCount']=None
    customers.update({k+'IntentCustomerCount':tiers.get(v) for k,v in [('low','LOW'),('medium','MEDIUM'),('high','HIGH')]})
    stats=dict(calls_total=total,answered_calls=answered,longer_calls=business,
        duration_total_seconds=seconds,duration_total_raw=str(seconds)+'秒' if seconds is not None else None,
        duration_average_seconds=ratio(seconds,main.get('analyze_call_count')),
        call_type={'呼入':main.get('call_in_count'),'呼出':main.get('call_out_count')},
        duration_bands={r['range_name']:r['call_count'] for r in allrows.get('3_4_1',[])},
        time_period={r['range_name']:r['call_count'] for r in allrows.get('3_5_1',[])},customer_metrics=customers,
        funnel=dict(labels=['总通话','应答通话','业务分析池（>10秒且排除internal/invalid）'],counts=counts,
                    overall_ratios=[ratio(n,total) for n in counts],adjacent_conversion=adjacent,
                    adjacent_loss=[1-v if v is not None else None for v in adjacent]),
        limitations=['大盘全量；业务池duration>10且排除internal/invalid，NULL分类不纳入。',
          '平均时长=total_seconds/analyze_call_count；SQL SUM按原查询行计，COUNT按独立call_id计。',
          '客户意向按手册SQL，缺评分可归LOW；不等于明确低意向。客户统计4/8分界与案例5分界不同。',
          'SQL标签可能截取括号前文本；加微为标签记录，不证明实际添加成功。',
          '不以差额推断客户拒绝、成交或D级客户原因。'] + (['漏斗不单调，不计算相邻转化。'] if invalid else []),
        source='SQL_REFERENCE.md', aggregate_results=allrows)
    cov=[dict(tag_name=r['tag_name'],nonempty_calls=r['call_count']) for r in allrows.get('4_3_1',[])]
    tags=[dict(tag_name=r['tag_name'],tag_value=r['tag_value'],count=r['call_count']) for r in allrows.get('4_2_1',[])]
    known=set(routes['统计用途']['分布统计']) | set(routes['统计用途']['仅作案例分析材料']) | set(routes['背景用途']) | set(routes['统计用途']['已有主表统计，不在第二章重复']); excluded=set(routes['统计用途']['不参与统计与抽样'])
    unknown=[r for r in allrows.get('4_1_1',[]) if r['label_name'] not in known|excluded]
    # No names/free-text are sent through the shared aggregate payload.
    allrows['4_1_1']=[r for r in allrows.get('4_1_1',[]) if r['label_name'] not in excluded]
    return stats,dict(tags=tags,coverage=[r for r in cov if r['tag_name'] in routes['统计用途']['分布统计']],preprocessing={'rules':'SQL_REFERENCE 4.2括号归并；不二次加工'}),cov,unknown
