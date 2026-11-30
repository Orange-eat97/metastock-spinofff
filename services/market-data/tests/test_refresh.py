from datetime import datetime, timezone
import pytest
from market_data.domain import Fault, digest, sessions
from market_data.refresh import plan_request, resolve_window, check_parent, replay_job
from market_data.planned_ingest import execute_plan
from market_data.providers import FIXTURE
from market_data.api import capabilities

NOW=datetime(2024,8,2,22,tzinfo=timezone.utc)


def test_refresh_capability_enabled_after_acceptance():
    advertised=capabilities()
    assert advertised['refresh'] is True
    assert advertised['refresh_preview'] is False


def request(**kwargs):
    return dict(provider='fixture',tickers=['GOLD'],start_date=None,end_date='2024-08-02',mode='refresh') | kwargs


def known():
    return {'GOLD':dict(exchange='XNYS',source='fixture',price_basis='raw_verified',start_date='2024-07-01')}


def test_missing_and_trailing_and_new_sessions():
    days=list(sessions('XNYS','2024-07-01','2024-08-02',NOW))
    observed=set(days[:-1])-{days[2]}
    p=plan_request(request(),4,known(),{'GOLD':observed},NOW)['_plan']
    assert p['symbols'][0]['ranges']==[[days[2],days[2]],[days[-10],days[-1]]]
    assert p['parent']==4 and p['cutoff']=='2024-08-02'
    assert p['symbols'][0]['start']=='2024-07-01'
    assert len(observed)>10
    check_parent(p,4)
    with pytest.raises(Fault,match='parent changed'): check_parent(p,5)


def test_explicit_bounds_and_new_ticker():
    days=list(sessions('XNYS','2024-07-01','2024-08-02',NOW))
    p=plan_request(request(start_date='2024-07-22'),4,known(),{'GOLD':set(days)},NOW)['_plan']
    assert p['symbols'][0]['ranges']==[[days[-10],days[-1]]]
    p=plan_request(request(tickers=['NEW'],end_date='2024-08-02'),None,{}, {},NOW)['_plan']
    assert p['symbols'][0]['start']=='2021-08-02'
    for a,b in p['symbols'][0]['ranges']:
        assert len(sessions('XNYS',a,b,NOW))<=252


def test_clock_boundary_and_default_replay():
    before=datetime(2024,7,3,16,59,tzinfo=timezone.utc)
    at=datetime(2024,7,3,17,tzinfo=timezone.utc)
    logical=request(end_date=None,mode='backfill')
    assert resolve_window(logical,before)[1]=='2024-07-02'
    assert resolve_window(logical,at)[1]=='2024-07-03'
    with pytest.raises(Fault,match='End exceeds'): resolve_window(request(end_date='2024-07-03'),before)
    saved=plan_request(logical,None,{}, {},at)
    row={'request_hash':digest(logical),'canonical_payload':saved,'run_id':'same'}
    later=datetime(2024,7,5,22,tzinfo=timezone.utc)
    assert plan_request(logical,None,{}, {},later)['end_date']=='2024-07-05'
    assert replay_job(row,logical) is row
    assert row['canonical_payload']['end_date']=='2024-07-03'
    with pytest.raises(Fault,match='different payload'): replay_job(row,logical | {'end_date':'2024-07-03'})


def test_dst_and_holiday():
    s=sessions('XNYS','2024-03-08','2024-03-11',NOW)
    assert s['2024-03-08'][0].endswith('14:30:00+00:00')
    assert s['2024-03-11'][0].endswith('13:30:00+00:00')
    assert '2024-07-04' not in sessions('XNYS','2024-07-03','2024-07-05',NOW)


def test_execute_frozen_ranges():
    days=list(sessions('XNYS','2024-07-01','2024-08-02',NOW))
    p=plan_request(request(),4,known(),{'GOLD':set(days)-{days[2]}},NOW)['_plan']
    calls=[]
    def fetch(tickers,a,b):
        calls.append((tickers,a,b))
        return [dict(FIXTURE[0],date=d) for d in sessions('XNYS',a,b,NOW)]
    bars,scopes,q=execute_plan(p,fixture_fetch=fetch)
    assert calls==[(['GOLD'],days[2],days[2]),(['GOLD'],days[-10],days[-1])]
    assert len(bars)==11 and q['missing']==0
    assert len(scopes['XNYS:GOLD']['sessions'])==len(days)
    assert q['planning_parent']==4


def test_fixture_unchanged_and_missing_ticker():
    p=plan_request(request(start_date='2024-07-01',end_date='2024-07-03',mode='backfill'),None,{}, {},NOW)['_plan']
    bars,_,q=execute_plan(p)
    assert len(bars)==3 and q['missing']==0
    p['symbols'].append(dict(p['symbols'][0],ticker='NOPE'))
    with pytest.raises(Fault,match='NOPE'): execute_plan(p)


def test_mixed_source_refused():
    with pytest.raises(Fault,match='different source'): plan_request(request(provider='yahoo'),4,known(),{},NOW)


def test_yahoo_requires_overlap_and_reconciles_old_anchor_after_long_gap():
    prior={'GOLD':dict(exchange='XNYS',source='yahoo',price_basis='vendor_reported_unverified',start_date='2024-07-01')}
    days=list(sessions('XNYS','2024-07-01','2024-08-02',NOW))
    p=plan_request(request(provider='yahoo'),4,prior,{'GOLD':set(days[:11])},NOW)['_plan']
    assert p['symbols'][0]['ranges']==[[days[1],days[-1]]]
    with pytest.raises(Fault,match='overlapping'):
        plan_request(request(provider='yahoo',start_date=days[11]),4,prior,{'GOLD':set(days[:11])},NOW)
