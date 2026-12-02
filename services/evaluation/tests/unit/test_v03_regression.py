"""v0.3 S4 regression oracles. Synthetic data only; metrics-1 is unchanged."""
from datetime import date
from math import sqrt
from statistics import mean, stdev

import pytest

from evaluation.application.evaluate_backtest import evaluate as evaluate_b
from evaluation.application.evaluate_screening import evaluate as evaluate_a
from evaluation.application.evaluate_forward import evaluate as evaluate_c
from evaluation.domain.comparison import validate_comparison
from evaluation.domain.errors import ServiceError
from evaluation.domain.forward import aggregate, events
from evaluation.domain.metrics import backtest

D = [date(2024, 7, d) for d in (1, 2, 3, 5, 8)]  # July 4 holiday


def bar(o, h, l, c, volume=100, basis='raw_verified'):
    return dict(open=o, high=h, low=l, close=c, volume=volume, price_basis=basis)


def coverage(**kw):
    return dict(price_basis='raw_verified', calendar_status='verified',
                action_coverage='verified', action_coverage_start=D[0],
                action_coverage_end=D[3]) | kw


def labels(i=1, signals=None, bars=None, cov=None, actions=(), horizons=(1, 2),
           grid=None, boundary=D[3], delisted=None):
    return events(i, D if grid is None else grid,
                  {D[0]: True} if signals is None else signals,
                  {D[0]: bar(10, 11, 9, 10), D[1]: bar(11, 12, 10, 12), D[2]: bar(13, 13, 13, 13)} if bars is None else bars,
                  coverage() if cov is None else cov, actions, horizons,
                  D[0], D[2], boundary, delisted)


def check(rows, name, value, n=None, reason=None, h=0, scope='universe', status=None):
    row = next(r for r in rows if r['metric_name'] == name and r['horizon_sessions'] == h and r['scope_key'] == scope)
    assert row['value'] == (None if value is None else pytest.approx(value, abs=1e-12))
    assert row['reason'] == reason
    assert row['status'] == (status or ('undefined' if value is None else 'ok'))
    if n is not None:
        assert row['sample_count'] == n
    return row


class RecordingRepo:
    """Application-boundary recorder, not a PostgreSQL parity substitute."""
    def __init__(self):
        self.metrics, self.events = [], []

    def stage(self, rid, metrics, events=()):
        self.metrics.extend(metrics)
        self.events.extend(events)

    def forward_summary(self, rid, horizons):
        return aggregate(self.events, horizons)


class Reader:
    def __init__(self, screening=(), conditions=(), forward=(), backtests=()):
        self.screening, self.conditions, self.forward, self.backtests = screening, conditions, forward, backtests

    def screening_rows(self, cfg):
        return self.screening, self.conditions

    def forward_batches(self, cfg):
        yield from self.forward

    def backtest_batches(self, cfg):
        yield from self.backtests


def job(ids=(1,), **kw):
    return dict(run_id='fixture', admitted_config=dict(
        compatibility=dict(universe=list(ids), date_range=[D[0].isoformat(), D[2].isoformat()]),
        request=dict(horizons=[1, 2]),
        signal=dict(semantics_version='explorer-2', market_revision=1,
                    warnings=['RETROSPECTIVE_DATA', {'code': 'UNVERIFIED_PRICE_BASIS'}]),
    ) | kw)


def backtest_job(ids=(1,)):
    # Use the actual strict S3 manifest rather than an incomplete test double.
    return job(ids,backtest=dict(execution_config={},execution_semantics='hypothetical-1',warnings=[]))


def account(i=1, equity=(1000, 1010, 1020), pnl=(20,), reason=None):
    if reason:
        return dict(instrument_id=i, status='unavailable', reason=reason), [], [], []
    result = dict(instrument_id=i, status='succeeded', initial_cash=1000,
                  final_equity=equity[-1], realised_pnl=sum(pnl), unrealised_pnl=0,
                  open_quantity=0, trade_count=len(pnl))
    return result, [dict(equity=v, quantity=10 if j == 1 else 0) for j,v in enumerate(equity)], [dict(net_pnl=v, holding_sessions=2) for v in pnl], []


def test_original_gold_all_three_packs():
    a = RecordingRepo()
    evaluate_a(job(), Reader(screening=[dict(instrument_id=1, status='passed')]), a, lambda: None)
    for name in ('requested_count', 'passed_count', 'available_count', 'coverage', 'match_rate', 'universe_match_rate'):
        check(a.metrics, name, 1, 1)
    b = RecordingRepo()
    evaluate_b(backtest_job(), Reader(backtests=[account()]), b, lambda: None)
    for name, value in [('total_return', .02), ('total_pnl', 20), ('max_drawdown', 0), ('win_rate', 1)]:
        check(b.metrics, name, value, scope='instrument:1')
    check(b.metrics, 'profit_factor', None, 1, 'no_losses', scope='instrument:1')
    rows, _ = labels()
    for r, ret, mfe in zip(rows, [12/11-1, 13/11-1], [12/11-1, 13/11-1]):
        assert r['status'] == 'valid'
        assert r['return_fraction'] == pytest.approx(ret)
        assert r['mfe_fraction'] == pytest.approx(mfe)
        assert r['mae_fraction'] == pytest.approx(10/11-1)


@pytest.mark.parametrize('kwargs,reason', [
    ({'actions': [D[1]]}, 'corporate_action'),
    ({'actions': [D[2]], 'horizons': [2]}, 'corporate_action'),
    ({'cov': coverage(action_coverage='unknown')}, 'unknown_action_coverage'),
    ({'cov': coverage(action_coverage_end=D[0])}, 'unknown_action_coverage'),
    ({'cov': coverage(price_basis='vendor_reported_unverified')}, 'unsupported_price_basis'),
    ({'cov': coverage(calendar_status='unknown')}, 'unknown_calendar'),
    ({'bars': {D[2]: bar(13, 14, 12, 13)}}, 'missing_or_invalid_bar'),
    ({'bars': {D[1]: bar(11, 12, 10, 12, 0)}}, 'zero_volume_entry'),
    ({'bars': {D[1]: bar(11, 12, 10, 12, basis='vendor_split_adjusted')}}, 'missing_or_invalid_bar'),
    ({'grid': D[:1]}, 'incomplete_calendar'),
    ({'delisted': D[0]}, 'delisted'),
    ({'boundary': None}, 'missing_coverage_boundary'),
])
def test_forward_unavailable_reasons_and_no_fabricated_returns(kwargs, reason):
    rows, _ = labels(**kwargs)
    row = rows[0]
    assert (row['status'], row['reason']) == ('unavailable', reason)
    assert all(row[k] is None for k in ('return_fraction', 'mfe_fraction', 'mae_fraction'))
    h = row['horizon_sessions']
    metrics = aggregate(rows, [h])
    check(metrics, 'event_count', 1, 1, h=h)
    check(metrics, 'unavailable_count', 1, 1, h=h)
    check(metrics, 'coverage', 0, 1, h=h)
    check(metrics, 'mean', None, 0, 'zero_denominator', h=h)
    check(metrics, 'sample_std', None, 0, 'insufficient_observations', h=h)


def test_screening_validity_does_not_imply_forward_or_backtest_eligibility():
    a = RecordingRepo()
    statuses = ['passed', 'rejected', 'unavailable']
    summary, warnings, _, _ = evaluate_a(job((1, 2, 3)), Reader(
        screening=[dict(instrument_id=i, status=s) for i,s in enumerate(statuses, 1)],
        conditions=[dict(instrument_id=i, node_id='entry', value_bool=v) for i,v in enumerate([True,False,None],1)]), a, lambda: None)
    assert summary['diagnostics_available']
    assert {'RETROSPECTIVE_DATA', 'UNVERIFIED_PRICE_BASIS'} <= set(warnings)
    check(a.metrics, 'coverage', 2/3, 3)
    check(a.metrics, 'match_rate', .5, 2)
    check(a.metrics, 'universe_match_rate', 1/3, 3)
    check(a.metrics, 'condition.entry.unknown_count', 1, 3)
    check(a.metrics, 'condition.entry.pass_rate', .5, 2)
    c = RecordingRepo()
    batches = [(1, D, {D[0]:True}, {D[1]:bar(11,12,10,12)}, coverage(action_coverage='unknown'), [], D[3], None)]
    _, cwarnings, _, _ = evaluate_c(job(), Reader(forward=batches), c, lambda: None)
    assert 'UNVERIFIED_PRICE_BASIS' in cwarnings
    assert c.events[0]['reason'] == 'unknown_action_coverage'
    check(c.metrics, 'coverage', 0, 1, h=1)
    b = RecordingRepo()
    evaluate_b(backtest_job(), Reader(backtests=[account(reason='unknown_action_coverage')]), b, lambda: None)
    check(b.metrics, 'total_return', None, reason='unknown_action_coverage', scope='instrument:1', status='not_available')
    check(b.metrics, 'valid_count', 0, 1)


def test_event_weighting_overlaps_holiday_and_censoring():
    # Symbol 1: two overlapping events, +20%, +10% at h=2.
    # Symbol 2: one -20% at h=2, plus one censored; one unknown decision.
    a, ua = labels(1, {D[0]:True,D[1]:True,D[2]:False},
                   {D[1]:bar(10,12,9,11), D[2]:bar(10,13,9,12), D[3]:bar(10,12,8,11)})
    b, ub = labels(2, {D[0]:True,D[1]:None,D[2]:True},
                   {D[1]:bar(10,11,9,10), D[2]:bar(10,11,7,8), D[3]:bar(10,12,8,10)})
    assert (ua,ub)==(0,1)
    rows = aggregate(a+b, [1,2]); vals=[.2,.1,-.2]
    check(rows,'event_count',4,4,h=2); check(rows,'valid_count',3,4,h=2)
    check(rows,'right_censored_count',1,4,h=2); check(rows,'coverage',.75,4,h=2)
    check(rows,'mean',1/30,3,h=2); check(rows,'median',.1,3,h=2)
    check(rows,'p10',-.14,3,h=2); check(rows,'p90',.18,3,h=2)
    check(rows,'sample_std',stdev(vals),3,h=2); check(rows,'hit_rate',2/3,3,h=2)
    assert (mean([.2,.1])-.2)/2 == pytest.approx(-.025)
    assert next(r for r in a if r['signal_session']==D[1] and r['horizon_sessions']==2)['endpoint_session']==D[3]
    censored=next(r for r in b if r['status']=='right_censored')
    assert censored['reason']=='beyond_revision_boundary' and censored['return_fraction'] is None


def test_backtest_sample_std_and_independent_distribution():
    equity=(1000,900,950); daily=[0,-.1,950/900-1]
    result, marks, trades, _=account(2,equity,(-50,))
    rows=backtest(result,marks,trades)
    check(rows,'max_drawdown',.1,3,scope='instrument:2')
    check(rows,'total_return',-.05,3,scope='instrument:2')
    check(rows,'annualized_volatility',stdev(daily)*sqrt(252),3,scope='instrument:2')
    check(rows,'sharpe',mean(daily)/stdev(daily)*sqrt(252),3,scope='instrument:2')
    check(rows,'profit_factor',0,1,scope='instrument:2')
    repo=RecordingRepo()
    summary,_,_,_=evaluate_b(backtest_job((1,2,3)),Reader(backtests=[account(), account(2,equity,(-50,)), account(3,reason='missing_bar')]),repo,lambda:None)
    assert summary['scope']=='independent simulations, not a portfolio'
    assert (summary['annualisation_sessions'],summary['risk_free_rate'])==(252,0)
    check(repo.metrics,'valid_count',2,3); check(repo.metrics,'unavailable_count',1,3)
    check(repo.metrics,'mean_instrument_return',-.015,2); check(repo.metrics,'total_closed_trade_count',2,2)


def comparison_run(**changes):
    comp=dict(market_revision=1,universe=[1,2],date_range=['2024-07-01','2024-07-03'],horizons=[1,2],price_basis={'signal_manifest':{'1':'raw_verified'}},execution_config=None,execution_semantics=None,signal_semantics='explorer-2',currency='USD')
    return dict(pack='C',metric_set_version='metrics-1',config=dict(compatibility=comp|changes,signal=dict(strategy_version_id='strategy-a')))


def test_comparison_versions_and_declared_dimension():
    a=comparison_run(); b=comparison_run(); b['config']['signal']['strategy_version_id']='strategy-b'
    assert validate_comparison([a,b])==[]
    for dim,value in [('market_revision',2),('signal_semantics','explorer-1'),('universe',[1]),('price_basis',{'signal_manifest':{'1':'vendor_reported_unverified'}})]:
        changed=comparison_run(**{dim:value})
        with pytest.raises(ServiceError) as e:
            validate_comparison([a,changed])
        assert e.value.http_status==409 and e.value.details['differences']==[dim]
        assert validate_comparison([a,changed],dim)==[dim]
    with pytest.raises(ServiceError):
        validate_comparison([a,comparison_run(market_revision=2,signal_semantics='explorer-1')],'market_revision')
    with pytest.raises(ServiceError):
        validate_comparison([a,b|{'pack':'B'}],'market_revision')
