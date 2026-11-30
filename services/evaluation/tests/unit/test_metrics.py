from datetime import date
import pytest
from evaluation.domain.metrics import screening, backtest
from evaluation.domain.forward import events, aggregate

def get(rows,name,h=0):
    return next(r for r in rows if r['metric_name']==name and r['horizon_sessions']==h)

def test_screening():
    rows=screening([1,2,3],[dict(instrument_id=i,status=s) for i,s in enumerate(['passed','rejected','unavailable'],1)], [dict(instrument_id=1,node_id='a',value_bool=True),dict(instrument_id=2,node_id='a',value_bool=False)])
    assert get(rows,'coverage')['value']==pytest.approx(2/3)
    assert get(rows,'match_rate')['value']==.5
    assert get(rows,'condition.a.unknown_count')['value']==1
    assert get(screening([],[],[]),'coverage')['reason']=='zero_denominator'
    assert get(screening([],[],[]),'condition_diagnostics')['status']=='not_available'

@pytest.mark.parametrize('equity,trades,expected', [([1000,1010,1020],[20],.02),([1000,1000,1000],[],0),([1000,900,950],[-50],-.05)])
def test_backtest(equity,trades,expected):
    r=dict(instrument_id=1,status='succeeded',initial_cash=1000,final_equity=equity[-1],realised_pnl=sum(trades),unrealised_pnl=0,trade_count=len(trades),open_quantity=0)
    rows=backtest(r,[dict(equity=v,quantity=0) for v in equity],[dict(net_pnl=v,holding_sessions=2) for v in trades])
    assert get(rows,'total_return')['value']==pytest.approx(expected)
    if not trades: assert get(rows,'sharpe')['reason']=='zero_variance'
    if trades==[20]: assert get(rows,'profit_factor')['reason']=='no_losses'
    if trades==[-50]: assert get(rows,'max_drawdown')['value']==pytest.approx(.1)

def test_forward():
    d=[date(2025,1,i) for i in (2,3,6,7)]
    bars={d[1]:dict(open=10,high=12,low=9,close=11,volume=100,price_basis='raw_verified'),d[2]:dict(open=11,high=13,low=10,close=12,volume=100,price_basis='raw_verified')}
    c=dict(price_basis='raw_verified',calendar_status='verified',action_coverage='verified',action_coverage_start=d[0],action_coverage_end=d[2])
    args=(1,d,{d[0]:True,d[1]:True,d[2]:True},bars,c,[],[1,2],d[0],d[2],d[2])
    rows,unknown=events(*args)
    assert unknown==0 and len(rows)==6
    assert rows[0]['return_fraction']==pytest.approx(.1)
    assert rows[0]['mfe_fraction']==pytest.approx(.2)
    assert rows[0]['mae_fraction']==pytest.approx(-.1)
    assert rows[3]['return_fraction']==pytest.approx(.2)
    assert rows[2]['status']=='right_censored'
    assert get(aggregate(rows,[1,2]),'valid_count',2)['value']==1
    for changed,reason in [({'action_coverage':'unknown'},'unknown_action_coverage'),({'price_basis':'vendor_reported_unverified'},'unsupported_price_basis')]:
        a=list(args); a[4]=c|changed; assert events(*a)[0][0]['reason']==reason
    a=list(args); a[5]=[d[1]]; assert events(*a)[0][0]['reason']=='corporate_action'
    a=list(args); a[3]={d[2]:bars[d[2]]}; assert events(*a)[0][0]['reason']=='missing_or_invalid_bar'
    a[3]=bars|{d[1]:bars[d[1]]|{'volume':0}}; assert events(*a)[0][0]['reason']=='zero_volume_entry'

def test_partial_and_open_position():
    r=dict(instrument_id=1,status='unavailable',reason='missing_bar')
    assert all(m['value'] is None and m['status']=='not_available' for m in backtest(r,[],[]))
    r=dict(instrument_id=1,status='succeeded',initial_cash=1000,final_equity=990,realised_pnl=-20,unrealised_pnl=10,trade_count=1,open_quantity=10)
    rows=backtest(r,[dict(equity=990,quantity=10)],[dict(net_pnl=-20,holding_sessions=2)])
    assert get(rows,'open_position_count')['value']==1
    assert get(rows,'exposure')['value']==1
    assert get(rows,'profit_factor')['value']==0
    assert get(rows,'annualized_volatility')['reason']=='insufficient_observations'


def test_empty_forward_aggregates():
    rows=aggregate([], [1])
    assert get(rows,'event_count',1)['value']==0
    assert get(rows,'hit_rate',1)['value'] is None
    assert get(rows,'coverage',1)['reason']=='zero_denominator'
