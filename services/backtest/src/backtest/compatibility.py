"""Executable acceptance spike; also guards worker startup."""
from datetime import date,timedelta
from decimal import Decimal as D
from uuid import UUID
from .adapters.backtesting_py import BacktestingPy
from .domain.events import Bar
from .domain.execution import Execution

def bars(prices):
    return [Bar(date(2025,1,2)+timedelta(days=i),D(o),max(D(o),D(c)),min(D(o),D(c)),D(c),100)
        for i,(o,c) in enumerate(prices)]

def run(prices,entry,exit_,**kw):
    return BacktestingPy().run(bars(prices),entry,exit_,Execution(initial_cash=D("1000"),quantity=10,**kw),UUID(int=1),1)

def require(condition):
    if not condition:
        raise RuntimeError("Backtesting compatibility spike failed")

def spike():
    r=run([("10","10"),("11","12"),("13","13")],[True,False,False],[False,True,False],use_exit_signal=True)
    require([e["equity"] for e in r.equity]==[1000,1010,1020])
    require(r.trades[0]["net_pnl"]==20 and r.trades[0]["holding_sessions"]==1)
    r=run([("10","10"),("10","12"),("11.5","11.5")],[True,True,False],[False]*3)
    require(r.trades[0]["net_pnl"]==15 and r.trades[0]["exit_reason"]=="target")
    r=run([("10","10"),("10","11")],[True,True],[False]*2)
    require(r.final["open_quantity"]==10 and r.final["unrealised_pnl"]==10 and not r.trades)
    r=run([("10","10")],[True],[False])
    require(r.orders[0]["status"]=="unfilled_end" and not r.fills and len(r.equity)==1)
    r=run([("10","10"),("101","101")],[True,False],[False]*2)
    require(r.orders[0]["status"]=="rejected" and not r.fills)
    r=run([("10","10"),("10","10")],[None,False],[None,False])
    require(not r.orders and r.final["final_equity"]==1000)
    r=run([("10","10"),("10","10")],[True,False],[True,False],use_exit_signal=True)
    require(not r.orders)
    r=run([("10","10"),("10","10"),("11","11")],[True,False,False],[False]*3,max_holding_sessions=1)
    require(r.trades[0]["exit_reason"]=="holding_limit")

if __name__=="__main__":
    spike()
    print("Compatibility spike passed")
