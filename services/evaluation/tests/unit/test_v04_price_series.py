"""Synthetic price-series acceptance oracles; no provider data or S3 imports."""
from datetime import date, timedelta
from statistics import stdev
from copy import deepcopy

import pytest
from evaluation.application.evaluate_forward import evaluate as evaluate_c
from evaluation.application.evaluate_backtest import evaluate as evaluate_b
from evaluation.application.evaluate_screening import evaluate as evaluate_a
from evaluation.domain.comparison import validate_comparison
from evaluation.domain.errors import ServiceError
from evaluation.domain.forward import events, aggregate
from evaluation.domain.research import backtest_mode, coverage_warnings, HYPOTHETICAL_WARNINGS
from test_v03_regression import RecordingRepo, Reader, job, account, check, D


BASE='vendor_reported_unverified'
SRC='synthetic-provider'

def bar(o,h,l,c,**kw):
    return dict(open=o,high=h,low=l,close=c,volume=100,price_basis=BASE,source=SRC)|kw


def cov(**kw):
    return dict(price_basis=BASE,source=SRC,calendar_status='verified',action_coverage='unknown',
                action_coverage_start=None,action_coverage_end=None,warnings=['RETROSPECTIVE','PROVISIONAL_TICKER_IDENTITY'])|kw


def gold(**kw):
    return {D[0]:bar(10,11,9,10,**kw),D[1]:bar(11,12,10,12,**kw),D[2]:bar(13,13,13,13,**kw)}


def labels(*,mode='price_series',bars=None,coverage=None,actions=(D[1],),signals=None,horizons=(1,2),grid=D,boundary=D[2],delisted=None):
    return events(1,grid,{D[0]:True} if signals is None else signals,gold() if bars is None else bars,
                  cov() if coverage is None else coverage,actions,horizons,D[0],D[2],boundary,delisted,mode=mode)


@pytest.mark.parametrize('basis',['raw_verified','vendor_split_adjusted','vendor_reported_unverified','vendor_total_return_adjusted'])
def test_gold_relaxed_same_series_and_strict_reasons(basis):
    c=cov(price_basis=basis); b=gold(price_basis=basis)
    strict,_=labels(mode='strict',bars=b,coverage=c)
    assert {r['reason'] for r in strict}=={'unknown_action_coverage' if basis in ('raw_verified','vendor_split_adjusted') else 'unsupported_price_basis'}
    rows,_=labels(bars=b,coverage=c)
    for r,price in zip(rows,(12,13)):
        assert r['status']=='valid' and r['reason'] is None
        assert (r['return_fraction'],r['mfe_fraction'],r['mae_fraction'])==pytest.approx((price/11-1,price/11-1,10/11-1))


def test_strict_action_precedence_and_opt_in():
    c=cov(price_basis='raw_verified',action_coverage='verified',action_coverage_start=D[0],action_coverage_end=D[2])
    b=gold(price_basis='raw_verified')
    strict,_=labels(mode='strict',bars=b,coverage=c)
    assert all(r['reason']=='corporate_action' for r in strict)
    relaxed,_=labels(bars=b,coverage=c)
    assert all(r['status']=='valid' for r in relaxed)


def test_split_shape_is_math_not_adjustment():
    b={D[1]:bar(100,105,99,101),D[2]:bar(50,52,49,50)}
    rows,_=labels(bars=b,actions=(D[2],),horizons=(2,))
    r=rows[0]
    assert r['entry_price']==100 and r['endpoint_price']==50
    assert (r['return_fraction'],r['mfe_fraction'],r['mae_fraction'])==pytest.approx((-.5,.05,-.51))


@pytest.mark.parametrize('change,reason',[
    ('missing','missing_or_invalid_bar'),('bad_ohlc','missing_or_invalid_bar'),('zero_price','missing_or_invalid_bar'),
    ('nan','missing_or_invalid_bar'),('null_price','missing_or_invalid_bar'),('negative_volume','missing_or_invalid_bar'),
    ('nan_volume','missing_or_invalid_bar'),('fractional_volume','missing_or_invalid_bar'),('zero_volume','zero_volume_entry'),
    ('mixed_basis','missing_or_invalid_bar'),('mixed_source','missing_or_invalid_bar'),('missing_source','missing_or_invalid_bar'),
    ('unknown_basis','unsupported_price_basis'),('unknown_calendar','unknown_calendar'),('no_boundary','missing_coverage_boundary'),
    ('delisted','delisted'),('incomplete_calendar','incomplete_calendar'),('censored','beyond_revision_boundary')])
def test_relaxed_keeps_quality_checks(change,reason):
    b=gold(); c=cov(); kwargs={}
    changes={'bad_ohlc':{'high':8},'zero_price':{'open':0},'nan':{'close':float('nan')},'null_price':{'close':None},
             'negative_volume':{'volume':-1},'nan_volume':{'volume':float('nan')},'fractional_volume':{'volume':1.5},
             'zero_volume':{'volume':0},'mixed_basis':{'price_basis':'raw_verified'},'mixed_source':{'source':'other'},'missing_source':{'source':None}}
    if change in changes: b[D[1]].update(changes[change])
    elif change=='missing': del b[D[1]]
    elif change=='unknown_basis': c['price_basis']='made-up'
    elif change=='unknown_calendar': c['calendar_status']='unknown'
    elif change=='no_boundary': kwargs['boundary']=None
    elif change=='delisted': kwargs['delisted']=D[0]
    elif change=='incomplete_calendar': kwargs['grid']=D[:1]
    elif change=='censored': kwargs['boundary']=D[0]
    rows,_=labels(bars=b,coverage=c,horizons=(1,),**kwargs)
    r=rows[0]; assert r['reason']==reason
    assert r['status']==('right_censored' if change=='censored' else 'unavailable')
    assert all(r[k] is None for k in ('return_fraction','mfe_fraction','mae_fraction'))


def test_mixed_source_in_middle_of_window_not_hidden_by_endpoints():
    b=gold(); b[D[2]]['source']='other'; b[D[3]]=bar(13,14,12,13)
    rows,_=labels(bars=b,horizons=(1,3),boundary=D[3])
    assert rows[0]['status']=='valid' and rows[1]['reason']=='missing_or_invalid_bar'


def test_unknown_and_censored_counts_and_equal_instrument_mean():
    b1={D[1]:bar(10,12,9,12),D[2]:bar(10,11,9,11)}
    b2={D[1]:bar(10,11,7,8)}
    batches=[(1,D,{D[0]:True,D[1]:True,D[2]:True},b1,cov(),[],D[2],None),
             (2,D,{D[0]:True,D[1]:False,D[2]:None},b2,cov(),[],D[2],None)]
    j=job((1,2),request={'horizons':[1],'research_mode':'price_series'},research_mode='price_series')
    repo=RecordingRepo(); summary,warnings,count,event_count=evaluate_c(j,Reader(forward=batches),repo,lambda:None)
    assert count==len(repo.metrics) and event_count==4
    check(repo.metrics,'event_count',4,4,h=1); check(repo.metrics,'valid_count',3,4,h=1)
    check(repo.metrics,'right_censored_count',1,4,h=1); check(repo.metrics,'coverage',.75,4,h=1)
    check(repo.metrics,'mean',1/30,3,h=1); check(repo.metrics,'mean_instrument_return',-.025,2,h=1)
    check(repo.metrics,'hit_rate',2/3,3,h=1); check(repo.metrics,'unknown_signal_count',1)
    check(repo.metrics,'sample_std',stdev([.2,.1,-.2]),3,h=1)
    check(repo.metrics,'p10',-.14,3,h=1); check(repo.metrics,'p90',.18,3,h=1)
    assert set(HYPOTHETICAL_WARNINGS)|{'UNKNOWN_ACTION_COVERAGE','RETROSPECTIVE','PROVISIONAL_TICKER_IDENTITY','DESCRIPTIVE_OVERLAPPING_EVENTS'}<=set(warnings)
    assert summary['research_mode']=='price_series' and 'not investor total return' in summary['return_definition']
    m=check(repo.metrics,'mean',.15,2,h=1,scope='instrument:1')
    assert m['provenance']['source']==SRC and m['provenance']['price_basis']==BASE and m['provenance']['market_revision']==1
    assert m['provenance']['metric_set_version']=='metrics-1'


def test_four_default_horizons_fixed_revision_prefix():
    # 25 synthetic expected sessions, not calendar days. Independent oracle
    # uses direct Python slices rather than the NumPy sliding window kernel.
    sessions=[]; d=date(2025,1,2)
    while len(sessions)<25:
        if d.weekday()<5: sessions.append(d)
        d+=timedelta(days=1)
    bars={d:bar(100+j,102+j,99+j,101+j) for j,d in enumerate(sessions)}
    signals={d:(j in (0,2,20,24)) if j!=1 else None for j,d in enumerate(sessions)}
    args=(1,sessions,signals,bars,cov(),[],[1,5,10,20],sessions[0])
    full,u=events(*args,sessions[-1],sessions[-1],mode='price_series')
    prefix,p=events(*args,sessions[2],sessions[-1],mode='price_series')
    assert u==p==1 and prefix==[r for r in full if r['signal_session']<=sessions[2]]
    for r in full:
        j=sessions.index(r['signal_session']); h=r['horizon_sessions']
        if j+h>=len(sessions):
            assert r['status']=='right_censored' and r['return_fraction'] is None
        else:
            window=[bars[d] for d in sessions[j+1:j+h+1]]; o=window[0]['open']
            assert (r['return_fraction'],r['mfe_fraction'],r['mae_fraction'])==pytest.approx((window[-1]['close']/o-1,max(b['high'] for b in window)/o-1,min(b['low'] for b in window)/o-1))
    m=aggregate(full,[1,5,10,20]); check(m,'event_count',4,4,h=20); check(m,'valid_count',2,4,h=20)


def test_zero_valid_events_remain_undefined():
    r=RecordingRepo(); j=job(request={'horizons':[1],'research_mode':'price_series'})
    evaluate_c(j,Reader(forward=[(1,D,{D[0]:True},{},cov(),[],D[2],None)]),r,lambda:None)
    check(r.metrics,'event_count',1,1,h=1); check(r.metrics,'coverage',0,1,h=1)
    for k in ('mean','hit_rate','mean_instrument_return'): check(r.metrics,k,None,0,'zero_denominator',h=1)


def test_price_series_backtest_uses_canonical_equity_and_native_metrics():
    a=account(); native=[dict(metric_name='Sharpe Ratio',value=2.3,unit='ratio',backend_version='fixture',status='ok',reason=None)]
    j=job((1,2),backtest=dict(execution_config={'research_mode':'price_series'},execution_semantics='hypothetical-price-series-1',implementation_version='s3-fixture',warnings=['REPORTED_CORPORATE_ACTIONS']),market_inputs={'1':cov(),'2':cov()})
    r=RecordingRepo(); summary,warnings,_,_=evaluate_b(j,Reader(backtests=[(*a[:3],native),account(i=2,reason='MISSING_SESSION')]),r,lambda:None)
    assert summary['research_mode']=='price_series' and 'not investor total return' in summary['return_definition']
    m=check(r.metrics,'total_return',.02,3,scope='instrument:1'); assert m['provenance']['execution_semantics']=='hypothetical-price-series-1'
    assert m['provenance']['source']==SRC and m['provenance']['research_mode']=='price_series'
    check(r.metrics,'profit_factor',None,1,'no_losses',scope='instrument:1'); check(r.metrics,'valid_count',1,2); check(r.metrics,'unavailable_count',1,2)
    check(r.metrics,'total_return',None,reason='MISSING_SESSION',scope='instrument:2',status='not_available')
    row=check(r.metrics,'backend.Sharpe Ratio',2.3,scope='instrument:1'); assert row['provenance']['backend_version']=='fixture'
    assert set(HYPOTHETICAL_WARNINGS)|{'UNKNOWN_ACTION_COVERAGE','REPORTED_CORPORATE_ACTIONS'}<=set(warnings)


@pytest.mark.parametrize('cfg,sem', [({},'hypothetical-price-series-1'),({'research_mode':'price_series'},'hypothetical-1'),({'research_mode':'price_series'},'unknown'),({},'execution-1'),({'research_mode':'other'},'hypothetical-1')])
def test_malformed_backtest_semantics_rejected(cfg,sem):
    with pytest.raises(ServiceError) as exc: backtest_mode(cfg,sem)
    assert exc.value.http_status==409


def comparison(pack,mode=None,**comp):
    config={'request':{},'compatibility':{'market_revision':1,'universe':[1],**comp}}
    if pack=='C' and mode is not None: config['request']['research_mode']=mode
    if pack=='B':
        config['compatibility'].update(execution_config={'quantity':10}|({'research_mode':mode} if mode else {}),execution_semantics='hypothetical-price-series-1' if mode=='price_series' else 'hypothetical-1')
    return dict(pack=pack,metric_set_version='metrics-1',config=config)


@pytest.mark.parametrize('pack',['B','C'])
def test_comparison_modes_and_legacy_compatibility(pack):
    a,b,c=comparison(pack),comparison(pack,'strict'),comparison(pack,'price_series')
    assert validate_comparison([a,b])==[]
    assert validate_comparison([c,deepcopy(c)])==[]
    for changed in (None,'execution_config','execution_semantics','price_basis','research_mode'):
        with pytest.raises(ServiceError) as exc: validate_comparison([a,c],changed)
        assert exc.value.code=='INCOMPATIBLE_COMPARISON'
    other=deepcopy(c); other['config']['compatibility']['market_revision']=2
    assert validate_comparison([c,other],'market_revision')==['market_revision']


def test_pack_a_diagnostics_on_off():
    j=job((1,2,3)); rows=[dict(instrument_id=i,status=s) for i,s in [(1,'passed'),(2,'rejected'),(3,'unavailable')]]
    r=RecordingRepo(); summary,_,count,_=evaluate_a(j,Reader(screening=rows),r,lambda:None)
    assert count==9 and summary['diagnostics_available'] is False
    check(r.metrics,'match_rate',.5,2); check(r.metrics,'condition_diagnostics',None,reason='missing_input',status='not_available')
    conditions=[dict(instrument_id=i,node_id='entry',value_bool=v) for i,v in [(1,True),(2,False),(3,None)]]
    r=RecordingRepo(); summary,_,_,_=evaluate_a(j,Reader(screening=rows,conditions=conditions),r,lambda:None)
    assert summary['diagnostics_available'] is True
    check(r.metrics,'match_rate',.5,2); check(r.metrics,'condition.entry.pass_rate',.5,2); check(r.metrics,'condition.entry.unknown_count',1,3)
    assert not any(m['metric_name']=='condition_diagnostics' for m in r.metrics)


def test_retrospective_adjustment_only_when_supported_by_declared_basis():
    assert 'RETROSPECTIVE_ADJUSTMENT' in coverage_warnings(cov(price_basis='vendor_total_return_adjusted'))
    assert 'RETROSPECTIVE' in coverage_warnings(cov()) and 'RETROSPECTIVE_ADJUSTMENT' not in coverage_warnings(cov())


def test_missing_backtest_manifest_fails_closed():
    r=RecordingRepo()
    with pytest.raises(ServiceError) as exc:
        evaluate_b(job(),Reader(backtests=[account()]),r,lambda:None)
    assert exc.value.code=='INVALID_ARTIFACT' and not r.metrics


def test_required_price_series_warnings_survive_response_cap():
    from evaluation.application.common import warning_codes
    codes=warning_codes({'signal':{'warnings':[f'AAA_{i:03d}' for i in range(100)]}},*HYPOTHETICAL_WARNINGS,'UNKNOWN_ACTION_COVERAGE','DESCRIPTIVE_OVERLAPPING_EVENTS')
    assert len(codes)==64 and set(HYPOTHETICAL_WARNINGS)|{'UNKNOWN_ACTION_COVERAGE','DESCRIPTIVE_OVERLAPPING_EVENTS'}<=set(codes)


def test_inconsistent_persisted_policy_not_silently_treated_as_strict():
    a=comparison('C'); a['config']['research_mode']='price_series'
    with pytest.raises(ServiceError) as exc: validate_comparison([a,comparison('C')])
    assert exc.value.code=='INVALID_ARTIFACT'


def test_action_warning_and_adjusted_basis_provenance():
    coverage=cov(price_basis='vendor_total_return_adjusted')
    r=RecordingRepo(); j=job(request={'horizons':[1,2],'research_mode':'price_series'})
    _,warnings,_,_=evaluate_c(j,Reader(forward=[(1,D,{D[0]:True},gold(price_basis='vendor_total_return_adjusted'),coverage,[D[1]],D[2],None)]),r,lambda:None)
    assert {'REPORTED_CORPORATE_ACTIONS','RETROSPECTIVE_ADJUSTMENT','UNKNOWN_ACTION_COVERAGE'}<=set(warnings)
    m=check(r.metrics,'mean',12/11-1,1,h=1,scope='instrument:1')
    assert m['provenance']['price_basis']=='vendor_total_return_adjusted'
    assert 'REPORTED_CORPORATE_ACTIONS' in m['provenance']['warnings']


def test_nonfinite_derived_return_never_published_as_valid():
    import numpy as np
    b={D[1]:bar(1e-308,1e308,1e-308,1e308)}
    with np.errstate(over='ignore',invalid='ignore'):
        rows,_=labels(bars=b,horizons=(1,))
    r=rows[0]; assert r['status']=='unavailable' and r['reason']=='non_finite'
    assert all(r[k] is None for k in ('return_fraction','mfe_fraction','mae_fraction'))
