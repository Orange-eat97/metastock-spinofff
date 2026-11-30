import numpy as np
import pytest
from signal_service.domain.ast import validate_strategy, Invalid
from signal_service.adapters.expression_numpy import Evaluator
from signal_service.application.evaluate import evaluate_symbol
from signal_service.application.screen import screen_rows
from datetime import date,timedelta

def field(x="close"): return {"field":x}
def lit(x): return {"literal":x}
def call(name,*args): return {"call":name,"args":list(args)}
def strategy(entry, **outputs):
    return dict(name="test",entry=entry,exit=None,outputs=outputs,semantics_version="explorer-1")
class Reference:
    version="fixture"
    def calculate(self,name,arrays,params):
        if name!="sma": raise ValueError("unsupported fixture function")
        x=arrays[0]; n=params[0]
        return np.r_[np.full(n-1,np.nan),[np.mean(x[i-n+1:i+1]) for i in range(n-1,len(x))]]
def ev(x,node,backend=None):
    return Evaluator({"close":np.array(x,dtype=float)},backend or Reference()).evaluate(node,"entry").values

@pytest.mark.parametrize("node", [call("lag",field(),lit(-1)),call("eval",lit(1)),call("sma",field(),lit(2.5)),call("gt",lit(True),lit(1)),{"field":"close; DROP TABLE x"}])
def test_invalid(node):
    with pytest.raises(Invalid): validate_strategy(strategy(node))

def test_strict_unknown_and_selected_branch():
    np.testing.assert_equal(ev([1,np.nan],call("and",lit(False),call("gt",field(),lit(0)))),[0,np.nan])
    np.testing.assert_equal(ev([1,2],call("if_else",lit(True),lit(3),call("div",field(),lit(0)))),[3,3])
    np.testing.assert_equal(ev([1,2],call("div",field(),lit(0))),[np.nan,np.nan])

def test_cross_lag_and_gaps():
    np.testing.assert_equal(ev([1,2,3,np.nan,1,3],call("cross_above",field(),lit(2))),[np.nan,0,1,np.nan,np.nan,1])
    np.testing.assert_equal(ev([1,2,3,np.nan,4,6],call("sma",field(),lit(2))),[np.nan,1.5,2.5,np.nan,np.nan,5])

def test_prefix():
    expr=call("gt",field(),call("sma",field(),lit(2)))
    x=[1,2,3,4,8]
    np.testing.assert_equal(ev(x,expr)[:3],ev(x[:3],expr))
    np.testing.assert_equal(ev(x,expr)[:3],ev(x[:3]+[999,999],expr)[:3])

def test_screen_exact():
    d=date(2025,1,2)
    rows,counts=screen_rows([3,1,2],{1:(True,{"x":3},None),2:(False,{"x":1},None)},d,["x"],"x")
    assert [r[0] for r in rows]==[2,1,3]
    assert counts==dict(requested=3,passed=1,rejected=1,unavailable=1,available=2)

def test_missing_and_warmup():
    days=[date(2025,1,2)+timedelta(days=i) for i in range(5)]
    vals=np.array([1,2,np.nan,4,5])
    s=strategy(call("gt",field(),call("sma",field(),lit(2))),price=field())
    rows=list(evaluate_symbol(s,days,{k:vals for k in ("open","high","low","close","volume")},days[0],days[-1],Reference(),True))
    assert [r[0][4] for r in rows]==["warmup",None,"missing_bar","warmup",None]
    assert [r[0][1] for r in rows]==[None,True,None,None,True]
    assert rows[2][0][5]=={"price":None}
    assert rows[0][1][0][0]=="entry"
