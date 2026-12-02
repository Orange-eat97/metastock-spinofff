"""Offline v0.4 provider/plan contract tests with synthetic data only."""
from dataclasses import replace
from datetime import datetime, timezone
import pandas as pd
import pytest

from market_data.action_policy import (canonical_ingestion_payload, REPORTED_ACTIONS,
                                       yahoo_scope_warnings, YAHOO_WARNINGS)
from market_data.domain import Fault, digest, sessions
from market_data.planned_ingest import execute_plan
from market_data.providers import yahoo_result
from market_data.refresh import plan_request, replay_job, check_parent

NOW = datetime(2024, 9, 6, 22, tzinfo=timezone.utc)
START, END = '2024-07-01', '2024-08-12'
DAYS = list(sessions('XNYS', START, END, NOW))
assert len(DAYS) == 30


def fake_result(symbol, start=START, end=END, *, exchange='NYQ', now=NOW,
                actions=None, meta_override=None, mutate=None, **kw):
    days = list(sessions('XNYS', start, end, now))
    df = pd.DataFrame({'Open': 10., 'High': 12., 'Low': 9., 'Close': 11.,
                       'Volume': 100, 'Dividends': 0., 'Stock Splits': 0., 'Adj Close': 4.},
                      index=pd.DatetimeIndex(days, tz='America/New_York'))
    for d, col, val in actions or []:
        if col not in df:
            df[col] = 0.
        df.loc[pd.Timestamp(d, tz='America/New_York'), col] = val
    if mutate is not None:
        df = mutate(df)
    calls = []
    class Fake:
        history_metadata = dict(symbol=symbol, exchangeName=exchange, currency='USD',
                                instrumentType='EQUITY', exchangeTimezoneName='America/New_York') | (meta_override or {})
        def history(self, **kwargs):
            calls.append(kwargs)
            return df
    result = yahoo_result(symbol, start, end, ticker_factory=lambda _: Fake(), now=now, **kw)
    assert calls[0]['actions'] is True and calls[0]['auto_adjust'] is False
    assert calls[0]['repair'] is False and calls[0]['back_adjust'] is False
    return result


def logical(**kw):
    return dict(provider='yahoo', tickers=['SYN'], start_date=START, end_date=END, mode='backfill') | kw


def plan(**kw):
    return plan_request(logical(**kw), None, {}, {}, NOW)['_plan']


def test_strict_thirty_sessions_and_canonical_compatibility():
    r = fake_result('SYN')
    assert len(r.rows) == 30 and r.exchange == 'XNYS' and r.basis == 'vendor_reported_unverified'
    assert not r.actions and r.warnings == YAHOO_WARNINGS
    assert r.rows[0]['close'] == 11
    original = logical()
    assert canonical_ingestion_payload(logical(action_policy='refuse')) == original
    assert digest(canonical_ingestion_payload(logical(action_policy='refuse'))) == digest(original)
    old = {'request_hash': digest(original), 'canonical_payload': original, 'run_id': 'original'}
    assert replay_job(old, canonical_ingestion_payload(logical(action_policy='refuse'))) is old
    with pytest.raises(Fault, match='different payload'):
        replay_job(old, logical(action_policy='allow_reported'))
    for invalid in (logical(action_policy=None), logical(action_policy='unsafe'),
                    logical(provider='fixture', action_policy='allow_reported')):
        with pytest.raises(Fault):
            canonical_ingestion_payload(invalid)
    assert 'action_policy' not in plan()
    assert plan(action_policy='allow_reported')['action_policy'] == 'allow_reported'


@pytest.mark.parametrize('field,value,kind', [('Dividends', 0.5, 'dividend'), ('Stock Splits', 2, 'split')])
def test_reported_action_only_relaxes_eligibility(field, value, kind):
    args = dict(actions=[(DAYS[0], field, value)])
    with pytest.raises(Fault) as exc:
        fake_result('SYN', **args)
    assert exc.value.error['code'] == 'ACTION_RECONCILIATION_REQUIRED'
    assert exc.value.error['details']['reason'] == 'reported_action_policy_refusal'
    clean = fake_result('SYN')
    relaxed = fake_result('SYN', action_policy='allow_reported', **args)
    assert relaxed.rows == clean.rows and relaxed.basis == clean.basis
    assert relaxed.actions == (dict(ticker='SYN', session_date=DAYS[0], action_type=kind, reported_value=float(value)),)
    assert REPORTED_ACTIONS in relaxed.warnings
    bars, scopes, report = execute_plan(plan(action_policy='allow_reported'), yahoo_fetch=lambda *a, **k: fake_result(*a, **k, **args))
    strict_bars, _, _ = execute_plan(plan(), yahoo_fetch=fake_result)
    assert bars == strict_bars  # old bar hashes and actual price/volume unchanged
    assert report['reported_actions']['total'] == 1
    assert report['reported_actions']['coverage'] == 'unknown'
    assert REPORTED_ACTIONS in scopes['XNYS:SYN']['provider_warnings']


@pytest.mark.parametrize('policy', ['refuse','allow_reported'])
@pytest.mark.parametrize('field,value,code', [
    ('Dividends', -1, 'PROVIDER_SCHEMA'), ('Stock Splits', float('nan'), 'PROVIDER_SCHEMA'),
    ('Stock Splits', float('inf'), 'PROVIDER_SCHEMA'), ('Dividends', float('-inf'), 'PROVIDER_SCHEMA'),
    ('Capital Gains', 1, 'ACTION_RECONCILIATION_REQUIRED'), ('Mergers', 1, 'PROVIDER_SCHEMA')])
def test_unknown_or_invalid_actions_refused(policy, field, value, code):
    with pytest.raises(Fault) as exc:
        fake_result('SYN', action_policy=policy, actions=[(DAYS[0], field, value)])
    assert exc.value.error['code'] == code


@pytest.mark.parametrize('exchange', ['NMS','NGM','NCM'])
def test_nasdaq_mapping(exchange):
    result = fake_result('SYN', exchange=exchange)
    assert result.exchange == 'XNAS'
    assert 'SHARED_US_REGULAR_SESSION_CALENDAR' in result.warnings
    assert plan()['symbols'][0]['exchange'] is None
    assert plan()['symbols'][0]['calendar_exchange'] == 'XNYS'
    bars, scopes, _ = execute_plan(plan(), yahoo_fetch=lambda *a, **k: fake_result(*a, **k, exchange=exchange))
    assert set(scopes) == {'XNAS:SYN'} and {b['stable_key'] for b in bars} == {'XNAS:SYN'}
    assert set(scopes['XNAS:SYN']['sessions']) == set(DAYS)


def test_two_exchanges_bounded_event_report_and_retained_warning():
    p = plan(action_policy='allow_reported', tickers=['SYN','NAS'])
    def fetch(t, a, b, **kw):
        return fake_result(t, a, b, **kw, exchange='NYQ' if t == 'SYN' else 'NMS',
                           actions=[(d, col, 1) for d in DAYS for col in ('Dividends','Stock Splits')])
    bars, scopes, q = execute_plan(p, yahoo_fetch=fetch)
    assert len(bars) == 60 and set(scopes) == {'XNYS:SYN','XNAS:NAS'}
    assert q['reported_actions']['total'] == 120 and len(q['reported_actions']['sample']) == 20
    assert q['reported_actions']['truncated'] is True
    assert q['reported_actions']['counts_by_symbol'] == {t: {'dividend':30,'split':30} for t in ['SYN','NAS']}
    assert sum(len(s['reported_actions']['sample']) for s in scopes.values()) == 20
    assert REPORTED_ACTIONS in yahoo_scope_warnings(YAHOO_WARNINGS, [REPORTED_ACTIONS, 'MISSING_SESSIONS'])
    assert 'MISSING_SESSIONS' not in yahoo_scope_warnings(YAHOO_WARNINGS, ['MISSING_SESSIONS'])


@pytest.mark.parametrize('meta', [{'exchangeName':'PCX'}, {'exchangeName':'NASDAQ'}, {'currency':'CAD'},
                                   {'instrumentType':'ETF'}, {'exchangeTimezoneName':'UTC'}, {'symbol':'OTHER'}])
def test_identity_metadata_refused(meta):
    with pytest.raises(Fault) as exc:
        fake_result('SYN', action_policy='allow_reported', meta_override=meta)
    assert exc.value.error['code'] == 'UNSUPPORTED_IDENTITY'


def test_known_exchange_drift_and_old_frozen_plan_refused():
    prior = {'SYN': dict(exchange='XNAS',source='yahoo',price_basis='vendor_reported_unverified',start_date=START)}
    p = plan_request(logical(mode='refresh',action_policy='allow_reported'), 4, prior, {'SYN':set(DAYS)}, NOW)['_plan']
    assert p['symbols'][0]['exchange'] == 'XNAS'
    check_parent(p,4)
    with pytest.raises(Fault, match='parent changed'): check_parent(p,5)
    with pytest.raises(Fault) as exc:
        execute_plan(p, yahoo_fetch=lambda *a, **k: fake_result(*a, **k, exchange='NYQ'))
    assert exc.value.error['code'] == 'PROVIDER_IDENTITY_MISMATCH'
    old = plan(); old['symbols'][0]['exchange']='XNYS'; old['symbols'][0].pop('calendar_exchange')
    with pytest.raises(Fault, match='frozen identity'):
        execute_plan(old, yahoo_fetch=lambda *a, **k: fake_result(*a, **k, exchange='NMS'))


def test_nasdaq_regular_session_proxy_boundaries():
    close = datetime(2024,7,3,17,tzinfo=timezone.utc)
    before = datetime(2024,7,3,16,59,tzinfo=timezone.utc)
    assert list(sessions('XNAS','2024-07-01','2024-07-05',close)) == ['2024-07-01','2024-07-02','2024-07-03']
    assert sessions('XNAS','2024-07-03','2024-07-03',close)['2024-07-03'][1] == '2024-07-03T17:00:00+00:00'
    assert not sessions('XNAS','2024-07-03','2024-07-03',before)
    assert not sessions('XNAS','2024-07-04','2024-07-07',close)
    assert sessions('XNAS','2024-03-08','2024-03-11',NOW) == sessions('XNYS','2024-03-08','2024-03-11',NOW)
    with pytest.raises(Fault) as exc:
        fake_result('NAS','2024-07-02','2024-07-03',exchange='NMS',now=before,
                    mutate=lambda f: f.set_axis(pd.DatetimeIndex(['2024-07-03'],tz='America/New_York')))
    assert exc.value.error['code'] == 'INVALID_SESSION'


@pytest.mark.parametrize('mutate,code', [
    (lambda df: df.iloc[:-1],'PROVIDER_PARTIAL'),
    (lambda df: df.assign(High=1),'INVALID_PROVIDER_BAR'),
    (lambda df: df.assign(Volume=-1),'INVALID_PROVIDER_BAR'),
    (lambda df: df.set_axis(df.index + pd.Timedelta(hours=1)), 'INVALID_SESSION'),
    (lambda df: df.drop(columns='Dividends'),'PROVIDER_SCHEMA')])
def test_opt_in_keeps_missing_invalid_bars_and_timestamp_refusal(mutate,code):
    with pytest.raises(Fault) as exc:
        execute_plan(plan(action_policy='allow_reported'), yahoo_fetch=lambda *a, **k: fake_result(*a,**k,mutate=mutate))
    assert exc.value.error['code'] == code


def test_alternate_adapter_cannot_smuggle_actions_or_wrong_identity():
    clean = fake_result('SYN')
    with pytest.raises(Fault,match='corporate actions'):
        execute_plan(plan(), yahoo_fetch=lambda *a,**k: replace(clean,actions=(dict(ticker='SYN',session_date=DAYS[0],action_type='split',reported_value=2),)))
    with pytest.raises(Fault,match='identity/session'):
        execute_plan(plan(action_policy='allow_reported'), yahoo_fetch=lambda *a,**k: replace(clean,actions=(dict(ticker='OTHER',session_date=DAYS[0],action_type='split',reported_value=2),)))


def test_long_gap_anchor_and_legacy_fixture_plan():
    prior={'SYN':dict(exchange='XNAS',source='yahoo',price_basis='vendor_reported_unverified',start_date=START)}
    p=plan_request(logical(mode='refresh'),4,prior,{'SYN':set(DAYS[:11])},NOW)['_plan']
    assert p['symbols'][0]['ranges']==[[DAYS[1],DAYS[-1]]]
    with pytest.raises(Fault,match='overlapping'):
        plan_request(logical(mode='refresh',start_date=DAYS[11]),4,prior,{'SYN':set(DAYS[:11])},NOW)
    old=plan_request(logical(provider='fixture',tickers=['GOLD'],start_date='2024-07-01',end_date='2024-07-03'),None,{}, {},NOW)['_plan']
    bars, scopes, report=execute_plan(old)
    assert len(bars)==3 and scopes['XNYS:GOLD']['price_basis']=='raw_verified'
    assert report['missing']==0 and 'reported_actions' not in report


def test_frozen_prior_warning_is_not_an_observed_event():
    prior={'SYN':dict(exchange='XNAS',source='yahoo',price_basis='vendor_reported_unverified',
                      start_date=START,warnings=[REPORTED_ACTIONS])}
    p=plan_request(logical(mode='refresh',action_policy='allow_reported'),4,prior,{'SYN':set(DAYS)},NOW)['_plan']
    assert p['symbols'][0]['prior_provider_warnings']==[REPORTED_ACTIONS]
    bars,scopes,report=execute_plan(p,yahoo_fetch=lambda *a,**kw:fake_result(*a,**kw,exchange='NMS'))
    assert len(bars)==10 and report['reported_actions']['total']==0
    assert REPORTED_ACTIONS in scopes['XNAS:SYN']['provider_warnings']
    assert REPORTED_ACTIONS in report['requested_symbols']['SYN']['warnings']
