"""v0.4 producer-shaped orchestration tests, no database or provider calls."""
import copy
import json
from pathlib import Path
from uuid import uuid4

import pytest

from coordinator.engine import Engine, Failed, Pending, digest, validate
from test_refresh_v03 import Store, Services, refresh_batch

STRATEGY = '00000000-0000-0000-0000-000000000001'
SIGNAL = '00000000-0000-0000-0000-000000000002'


def config():
    return {'mode':'research','market_revision':7,'instrument_ids':[102,101,101],
            'strategy_version_id':STRATEGY,'start_date':'2024-07-01','end_date':'2024-07-03',
            'as_of':'2024-07-03','packs':['A','B','C'],'execution':{'quantity':10},'horizons':[1,2]}


def relaxed(refresh=False):
    c = dict(config(), research_mode='price_series', diagnostics=True)
    if refresh:
        c.pop('instrument_ids'); c['tickers'] = ['B','A']
        c['market_revision'] = 'head_at_submission'
        c['refresh'] = {'provider':'yahoo','tickers':['B','A'],'mode':'refresh',
                        'start_date':c['start_date'],'end_date':c['end_date'],
                        'action_policy':'allow_reported'}
    return c


class V04(Services):
    def __init__(self, revision=8):
        super().__init__(revision)
        self.action_policies=['refuse','allow_reported']
        self.modes={'backtest':['strict','price_series'],'evaluation':['strict','price_series']}
        self.compact=False

    def metadata(self, service):
        m=super().metadata(service); c=m['capabilities']
        if service=='market':
            c['provider_limits']={'yahoo':{'action_policy':'refuse','action_policies':self.action_policies}}
        if service in self.modes:
            c['research_modes']=self.modes[service]
        if service=='backtest':
            c['execution_semantics_by_mode']={'strict':'hypothetical-1','price_series':'hypothetical-price-series-1'}
        return copy.deepcopy(m)

    def submit(self, service, operation, envelope):
        # Parent implementation may raise after acceptance. Decorate durable reply
        # before the response is optionally lost or abbreviated.
        lose=self.lose; self.lose=None
        result=super().submit(service,operation,envelope)
        self.lose=lose
        stored=self.jobs[envelope['idempotency_key']]
        if stored['status']=='succeeded':
            if operation=='ingestions':
                stored['warnings']=['UNKNOWN_ACTION_COVERAGE','RETROSPECTIVE','REPORTED_CORPORATE_ACTIONS']
            if operation in ('backtests','forward-evaluations'):
                stored['warnings']=['PRICE_SERIES_HYPOTHETICAL','CORPORATE_ACTION_ACCOUNTING_NOT_MODELED','UNKNOWN_ACTION_COVERAGE']
                stored['summary']={'succeeded':1,'unavailable':1,'reasons':{'MISSING_SESSION':1},
                                   'research_mode':'price_series'}
                if operation=='backtests':
                    stored['summary']['execution_semantics']='hypothetical-price-series-1'
        if lose==operation:
            self.lose=None; raise Pending('LOST_RESPONSE')
        response=copy.deepcopy(stored)
        if self.compact: response.pop('summary')
        return response


@pytest.mark.parametrize('mode', ['strict',None])
def test_old_config_hash_and_payloads(mode):
    c=config()
    if mode: c.update(research_mode=mode); c['execution']['research_mode']=mode
    assert digest(validate(c))=='e20eb02a280c48dd43eed777ee851e1549f49c78817cd7c26f89bd5fda9d529d'
    s,f=Store(c),Services()
    m=Engine(s,f).run(s.id)
    assert m['state']=='complete'
    b=f.operations('backtests')[0]['payload']; c=f.operations('forward-evaluations')[0]['payload']
    # Use a fixed run ID to check the exact v0.3 reference hashes.
    assert digest(dict(b,signal_run_id=SIGNAL))=='75298e5d2998e6601aad7ebe79359ea1d98aedac3761d9f02dcacc26008a9fbc'
    assert digest(dict(c,signal_run_id=SIGNAL))=='a02d91ac7933d763acd47d357f426079fe0d577e3cf18f4e7be6d9fe9cf346af'
    assert 'research_mode' not in b['execution'] and 'research_mode' not in c


def test_legacy_refresh_hash():
    c={'mode':'refresh','refresh':{'provider':'yahoo','tickers':['AAPL'],'mode':'refresh','start_date':'2024-07-01','end_date':'2024-07-03'}}
    s,f=Store(c),Services()
    assert Engine(s,f).run(s.id)['state']=='complete'
    assert digest(f.operations('ingestions')[0]['payload'])=='e686bd2049252ad91e9a8c52fb9b5048f067808d71c318c2c3127dd9e55dddc1'
    assert 'action_policy' not in f.operations('ingestions')[0]['payload']


@pytest.mark.parametrize('policy', [None,True,'relaxed','',[],{}])
def test_invalid_top_policy(policy):
    with pytest.raises(ValueError): validate(dict(config(),research_mode=policy))


@pytest.mark.parametrize('top,nested',[('strict','price_series'),('price_series','strict'),(None,'price_series'),('price_series','bad'),('price_series',None)])
def test_conflicting_nested_policy(top,nested):
    c=config(); c['execution']['research_mode']=nested
    if top is not None: c['research_mode']=top
    with pytest.raises(ValueError): validate(c)


@pytest.mark.parametrize('policy',[None,False,'allow','',[],{}])
def test_invalid_action_policy(policy):
    c=relaxed(True); c['refresh']['action_policy']=policy
    with pytest.raises(ValueError): validate(c)


def test_no_relaxed_fixture_or_screen_simulation_policy():
    c=relaxed(True); c['refresh']['provider']='fixture'
    with pytest.raises(ValueError): validate(c)
    with pytest.raises(ValueError): validate(dict(refresh_batch(),research_mode='price_series'))
    with pytest.raises(ValueError): validate(dict(relaxed(),packs=['A']))


@pytest.mark.parametrize('revision',[7,8])
@pytest.mark.parametrize('nested',[False,True])
def test_historical_abc_full_lineage_and_quality_summary(revision,nested):
    c=relaxed(True)
    c.pop('strategy_version_id'); c['strategy']={'name':'example','entry':{'literal':True},'semantics_version':'explorer-2'}
    if nested: c['execution']['research_mode']='price_series'
    s,f=Store(c),V04(revision); f.compact=True
    m=Engine(s,f).run(s.id)
    assert m['state']=='complete' and len(f.posts)==9
    assert m['resolved']['market_revision']==revision
    assert m['resolved']['publication_unchanged']==(revision==7)
    assert s.head_calls==1 and len(f.operations('strategies'))==1
    assert f.operations('ingestions')[0]['payload']['action_policy']=='allow_reported'
    assert f.operations('publications')[0]['payload']['allow_partial'] is False
    signal=f.operations('signals')[0]['payload']
    assert (signal['start_date'],signal['end_date'],signal['instrument_ids'],signal['market_revision'],signal['diagnostics'])==('2024-07-01','2024-07-03',[101,102],revision,True)
    sig=m['steps']['explorer/0/signals']['result_ids']['signal_run_id']
    for op in ('screenings','backtests','forward-evaluations'):
        assert f.operations(op)[0]['payload']['signal_run_id']==sig
    b=f.operations('backtests')[0]['payload']; q=f.operations('forward-evaluations')[0]['payload']
    assert b['execution']['research_mode']==q['research_mode']=='price_series'
    assert b['market_revision']==revision
    assert 'research_mode' not in f.operations('backtest-evaluations')[0]['payload']
    assert 'research_mode' not in f.operations('screening-evaluations')[0]['payload']
    assert m['steps']['ingest']['warnings']==['UNKNOWN_ACTION_COVERAGE','RETROSPECTIVE','REPORTED_CORPORATE_ACTIONS']
    for name in ('backtest','C'):
        step=m['steps']['explorer/0/'+name]
        assert 'PRICE_SERIES_HYPOTHETICAL' in step['warnings']
        assert step['summary']['unavailable']==1 and step['summary']['reasons']=={'MISSING_SESSION':1}
    assert m['steps']['explorer/0/backtest']['summary']['execution_semantics']=='hypothetical-price-series-1'
    s.rev=99
    assert Engine(s,f).run(s.id)==m and len(f.posts)==9


@pytest.mark.parametrize('operation',['backtests','forward-evaluations','ingestions','publications','strategies'])
def test_lost_accepted_response_resumes_without_rechecking_changed_capabilities(operation):
    c=relaxed(True); c.pop('strategy_version_id'); c['strategy']={'name':'x','entry':{'literal':True}}
    s,f=Store(c),V04(); f.lose=operation
    with pytest.raises(Pending): Engine(s,f).run(s.id)
    # Disable only the already accepted operation's new feature, leaving future
    # independent jobs available. Accepted key must be looked up before validation.
    if operation=='backtests': f.modes['backtest']=[]
    if operation=='forward-evaluations': f.modes['evaluation']=[]
    if operation in ('ingestions','publications'): f.action_policies=[]
    s.rev=9
    m=Engine(s,f).run(s.id)
    assert m['state']=='complete' and m['resolved']['market_revision']==8
    assert len(f.operations(operation))==1
    assert all(step['attempt']==1 for step in m['steps'].values())


@pytest.mark.parametrize('service,step,op',[('backtest','backtest','backtests'),('evaluation','C','forward-evaluations')])
def test_capability_refusal_no_fallback_independent_branch_continues(service,step,op):
    s,f=Store(relaxed()),V04(); f.modes[service]=['strict']
    m=Engine(s,f).run(s.id)
    assert m['state']=='partial' and m['steps']['explorer/0/A']['state']=='succeeded'
    assert m['steps']['explorer/0/'+step]['error']['code']=='UNSUPPORTED_RESEARCH_MODE'
    assert not f.operations(op)
    if step=='backtest': assert m['steps']['explorer/0/B']['state']=='blocked' and m['steps']['explorer/0/C']['state']=='succeeded'
    count=len(f.posts); Engine(s,f,True).run(s.id); assert len(f.posts)==count


def test_action_capability_refusal_and_batch_passthrough():
    c=refresh_batch(); c['refresh']['action_policy']='allow_reported'
    s,f=Store(c),V04(); f.action_policies=['refuse']
    m=Engine(s,f).run(s.id)
    assert m['error']=='UNSUPPORTED_ACTION_POLICY' and not f.posts
    s,f=Store(c),V04(); m=Engine(s,f).run(s.id)
    assert m['state']=='complete' and len(f.operations('ingestions'))==1
    assert f.operations('ingestions')[0]['payload']['action_policy']=='allow_reported'
    assert not f.operations('backtests') and not f.operations('forward-evaluations')


@pytest.mark.parametrize('step',['backtest','C'])
def test_explicit_retry_only_failed_branch(step):
    s,f=Store(relaxed()),V04(); f.failure=('/'+step+'/','WORKER_LOST')
    m=Engine(s,f).run(s.id); assert m['state']=='partial'
    successful={key:copy.deepcopy(v) for key,v in m['steps'].items() if v['state']=='succeeded'}
    if step=='backtest': assert m['steps']['explorer/0/B']['state']=='blocked'
    count=len(f.posts); Engine(s,f).run(s.id); assert len(f.posts)==count
    f.failure=None; m=Engine(s,f,True).run(s.id)
    assert m['state']=='complete' and m['steps']['explorer/0/'+step]['attempt']==2
    assert all(m['steps'][k]==v for k,v in successful.items())


@pytest.mark.parametrize('code',['STALE_PARENT','ACTION_RECONCILIATION_REQUIRED','HISTORY_RECONCILIATION_REQUIRED'])
def test_reconciliation_never_repins_or_resubmits(code):
    s,f=Store(relaxed(True)),V04(); f.failure=('/ingest/',code)
    assert Engine(s,f).run(s.id)['error']==code
    s.rev=9
    assert Engine(s,f,True).run(s.id)['error']==code
    assert s.head_calls==1 and s.m['resolved']['expected_parent_revision']==7
    assert 'market_revision' not in s.m['resolved'] and len(f.posts)==1


@pytest.mark.parametrize('mode',['backtest','forward'])
def test_standalone_existing_signal_mode(mode):
    class Existing(Store):
        def signal(self,sid):
            assert sid==SIGNAL
            return {'market_revision':7,'universe':[101,102],'strategy_version_id':STRATEGY,'start_date':'2024-07-01','end_date':'2024-07-03'}
    c={'mode':mode,'signal_run_id':SIGNAL,'start_date':'2024-07-01','end_date':'2024-07-03','research_mode':'price_series'}
    s,f=Existing(c),V04(); m=Engine(s,f).run(s.id)
    assert m['state']=='complete' and not f.operations('signals') and not f.operations('ingestions')
    op='backtests' if mode=='backtest' else 'forward-evaluations'
    p=f.operations(op)[0]['payload']; assert p['signal_run_id']==SIGNAL
    assert (p['execution'] if mode=='backtest' else p)['research_mode']=='price_series'


def test_new_sample_valid_and_opt_in_distinct():
    c=json.loads((Path(__file__).parents[1]/'examples/research-price-series.json').read_text())
    assert validate(c)['research_mode']=='price_series'
    assert digest(validate(relaxed()))!=digest(validate(config()))


def test_explicit_refusal_is_not_relaxed():
    c=refresh_batch(); c['refresh']['action_policy']='refuse'
    s,f=Store(c),V04()
    assert Engine(s,f).run(s.id)['state']=='complete'
    assert f.operations('ingestions')[0]['payload']['action_policy']=='refuse'


def test_yahoo_backfill_explicit_policy_checks_provider():
    c=relaxed(True); c['refresh']['mode']='backfill'
    s,f=Store(c),V04(); f.providers=['fixture']
    assert Engine(s,f).run(s.id)['error']=='UNSUPPORTED_PROVIDER'
    assert not f.posts


def test_legacy_inflight_backtest_resumes_after_new_publication():
    c=config(); c['market_revision']='head_at_submission'
    old,f=Store(c),V04(); f.lose='backtests'
    with pytest.raises(Pending): Engine(old,f).run(old.id)
    original=copy.deepcopy(old.m['steps']['explorer/0/backtest'])
    new=Store(relaxed(True)); assert Engine(new,f).run(new.id)['resolved']['market_revision']==8
    old.rev=8; f.modes={'backtest':[],'evaluation':[]}
    result=Engine(old,f).run(old.id)
    assert result['state']=='complete' and result['resolved']['market_revision']==7
    step=result['steps']['explorer/0/backtest']
    assert step['request_hash']==original['request_hash'] and step['envelope']==original['envelope']
    assert 'research_mode' not in step['envelope']['payload']['execution']
    assert 'research_mode' not in result['steps']['explorer/0/C']['envelope']['payload']
    assert step['attempt']==1
