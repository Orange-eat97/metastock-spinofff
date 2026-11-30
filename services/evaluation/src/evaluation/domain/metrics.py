"""Canonical metrics-1; values are fractions, not percentages."""
from math import isfinite, sqrt
import numpy as np


def metric(name, value, unit='fraction', n=None, reason=None, *, instrument=None, horizon=0, scope=None, unavailable=False):
    if value is not None and not isfinite(float(value)):
        value, reason = None, 'non_finite'
    return dict(scope_key=scope or ('universe' if instrument is None else f'instrument:{instrument}'),
                instrument_id=instrument, metric_name=name, horizon_sessions=horizon,
                value=None if value is None else float(value), unit=unit, sample_count=n,
                status='ok' if value is not None else ('not_available' if unavailable else 'undefined'),
                reason=None if value is not None else reason or 'missing_input')


def ratio(a, b):
    return a / b if b else None


def screening(universe, rows, conditions):
    statuses = {r['instrument_id']: r['status'] for r in rows}
    if len(rows) != len(statuses) or set(statuses) != set(universe) or not set(statuses.values()) <= {'passed','rejected','unavailable'}:
        raise ValueError('inconsistent screening population')
    n = len(universe)
    p, r, u = (list(statuses.values()).count(s) for s in ('passed','rejected','unavailable'))
    out = [metric(k,v,'count',n) for k,v in dict(requested_count=n,passed_count=p,rejected_count=r,unavailable_count=u,available_count=p+r).items()]
    out += [metric(k,ratio(a,b),n=b,reason='zero_denominator') for k,a,b in [('coverage',p+r,n),('match_rate',p,p+r),('universe_match_rate',p,n)]]
    nodes = {}
    for row in conditions:
        nodes.setdefault(row['node_id'], {})[row['instrument_id']] = row['value_bool']
    if not nodes:
        out.append(metric('condition_diagnostics',None,'count',reason='missing_input',unavailable=True))
    for node, values in sorted(nodes.items()):
        t = sum(values.get(i) is True for i in universe)
        f = sum(values.get(i) is False for i in universe)
        failed = sum(values.get(i) is False and statuses[i]=='rejected' for i in universe)
        for k,v in [('true_count',t),('false_count',f),('unknown_count',n-t-f),('rejected_failed_count',failed)]:
            out.append(metric(f'condition.{node}.{k}',v,'count',n))
        out.append(metric(f'condition.{node}.pass_rate',ratio(t,t+f),n=t+f,reason='zero_denominator'))
    return out


BACKTEST_UNITS = dict(total_return='fraction', total_pnl='USD', realised_pnl='USD', unrealised_pnl='USD', max_drawdown='fraction', annualized_volatility='fraction', sharpe='ratio', closed_trade_count='count', open_position_count='count', win_rate='fraction', expectancy='USD', profit_factor='ratio', average_holding_sessions='sessions', exposure='fraction')


def backtest(result, equity, trades):
    i = result['instrument_id']
    def m(k,v=None,n=None,reason=None,unavailable=False):
        return metric(k,v,BACKTEST_UNITS[k],n,reason,instrument=i,unavailable=unavailable)
    if result['status'] != 'succeeded':
        return [m(k,reason=result.get('reason') or 'missing_input',unavailable=True) for k in BACKTEST_UNITS]
    initial = float(result['initial_cash'])
    e = np.array([float(r['equity']) for r in equity])
    if not len(e) or not np.all(np.isfinite(e)) or initial <= 0 or np.any(e < 0) or not np.isclose(e[-1],float(result['final_equity']),rtol=1e-12,atol=1e-10) or len(trades)!=result['trade_count']:
        raise ValueError('inconsistent backtest artifact')
    prev = np.r_[initial,e[:-1]]
    daily = e/prev-1 if np.all(prev>0) else None
    sd = float(np.std(daily,ddof=1)) if daily is not None and len(e)>=2 else None
    peak = np.maximum.accumulate(np.r_[initial,e])[1:]
    pnl = np.array([float(t['net_pnl']) for t in trades]); n=len(pnl)
    losses = -pnl[pnl<0].sum(); wins=pnl[pnl>0].sum()
    risk_reason = 'zero_denominator' if daily is None else 'insufficient_observations' if sd is None else 'zero_variance'
    return [m('total_return',e[-1]/initial-1,len(e)),m('total_pnl',e[-1]-initial,len(e)),m('realised_pnl',result['realised_pnl'],n),m('unrealised_pnl',result['unrealised_pnl']),m('max_drawdown',np.max((peak-e)/peak),len(e)),m('annualized_volatility',None if sd is None else sd*sqrt(252),len(e),risk_reason),m('sharpe',float(np.mean(daily))/sd*sqrt(252) if sd else None,len(e),risk_reason),m('closed_trade_count',n,n),m('open_position_count',int(result['open_quantity']>0)),m('win_rate',ratio(int((pnl>0).sum()),n),n,'no_closed_trades'),m('expectancy',pnl.mean() if n else None,n,'no_closed_trades'),m('profit_factor',ratio(wins,losses),n,'no_closed_trades' if not n else 'no_losses'),m('average_holding_sessions',np.mean([t['holding_sessions'] for t in trades]) if n else None,n,'no_closed_trades'),m('exposure',sum(r['quantity']>0 for r in equity)/len(e),len(e))]


def distribution(values):
    n=len(values)
    return {'mean':np.mean(values) if n else None,'median':np.median(values) if n else None,'p10':np.quantile(values,.1) if n else None,'p90':np.quantile(values,.9) if n else None}
