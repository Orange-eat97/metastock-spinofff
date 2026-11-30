import numpy as np
import pytest
from datetime import date, timedelta
from signal_service.adapters.expression_numpy import Evaluator
from signal_service.application.evaluate import evaluate_symbol
from signal_service.application.screen import screen_rows
from signal_service.domain.ast import validate_strategy, Invalid
from signal_service.domain.function_spec import registry
from test_expressions import field, lit, call, Reference

NAN = np.nan
C = field()
COND = call("gt",field("volume"),lit(0))

def run(node, close, condition=None, **extra):
    fields={"close":np.asarray(close,dtype=float), **{k:np.asarray(v,dtype=float) for k,v in extra.items()}}
    if condition is not None:
        fields["volume"]=np.asarray(condition,dtype=float)
    return Evaluator(fields,Reference(),"explorer-2").evaluate(node,"entry").values

@pytest.mark.parametrize("node,expected",[
    (call("bars_since",COND),[NAN,0,1,2,0,1]),
    (call("value_when",lit(1),COND,C),[NAN,12,12,12,14,14]),
    (call("value_when",lit(2),COND,C),[NAN,NAN,NAN,NAN,12,12]),
    (call("recent_event",COND,lit(2)),[NAN,1,1,0,1,1]),
    (call("count_true",COND,lit(2)),[NAN,1,1,0,1,1]),
])
def test_event_oracles(node,expected):
    close=[10,12,13,15,14,16]; condition=[0,1,0,0,1,0]
    np.testing.assert_equal(run(node,close,condition),expected)
    np.testing.assert_equal(run(node,close[:4],condition[:4]),expected[:4])
    np.testing.assert_equal(run(node,close[:4]+[999,999],condition[:4]+[1,1])[:4],expected[:4])

@pytest.mark.parametrize("node,expected",[
    (call("bars_since",COND),[0,1,NAN,NAN,0,1]),
    (call("value_when",lit(1),COND,C),[10,10,NAN,NAN,14,14]),
    (call("value_when",lit(2),COND,C),[NAN]*6),
    (call("count_true",COND,lit(2)),[NAN,1,NAN,NAN,1,1]),
    (call("recent_event",COND,lit(2)),[NAN,1,NAN,NAN,1,1]),
])
def test_gap_reset(node,expected):
    np.testing.assert_equal(run(node,[10,11,12,13,14,15],[1,0,NAN,0,1,0]),expected)

def test_unknown_event_value_not_skipped():
    v=call("div",C,field("high"))
    n1=call("value_when",lit(1),COND,v)
    n2=call("value_when",lit(2),COND,v)
    close=[10,12,13,15,14,16]; condition=[1,1,0,0,1,0]; high=[1,0,0,1,1,1]
    np.testing.assert_equal(run(n1,close,condition,high=high),[10,NAN,NAN,NAN,14,14])
    np.testing.assert_equal(run(n2,close,condition,high=high),[NAN,10,10,10,NAN,NAN])
    # A known false event condition and unknown value do not reset event history.
    b=call("value_when",lit(1),COND,call("gt",C,lit(12)))
    np.testing.assert_equal(run(b,close,condition),[0,0,0,0,1,1])

def test_cum_wilders():
    np.testing.assert_equal(run(call("cum",C),[1,2,3,NAN,4,5]),[1,3,6,NAN,4,9])
    node=call("wilders",C,lit(3))
    expected=[NAN,NAN,2,8/3,31/9,NAN,NAN,NAN,8]
    data=[1,2,3,4,5,NAN,7,8,9]
    np.testing.assert_allclose(run(node,data),expected,atol=1e-12)
    np.testing.assert_allclose(run(node,data[:5]),expected[:5],atol=1e-12)
    np.testing.assert_equal(run(call("wilders",C,lit(1)),data),data)

@pytest.mark.parametrize("node,expected",[
    (call("maximum",C,field("high")),[4,8,6,5]),
    (call("minimum",C,field("high")),[3,1,2,2]),
    (call("sub",C,call("lag",C,lit(1))),[NAN,5,-6,3]),
])
def test_math(node,expected):
    np.testing.assert_equal(run(node,[3,8,2,5],high=[4,1,6,2]),expected)

def test_trig_and_domain():
    np.testing.assert_allclose(run(call("sin",C),[0,np.pi/2,np.pi]),[0,1,0],atol=1e-15)
    np.testing.assert_allclose(run(call("cos",C),[0,np.pi/2,np.pi]),[1,0,-1],atol=1e-15)
    np.testing.assert_allclose(run(call("atan2",C,field("high")),[1,0,-1],high=[0,-1,0]),[np.pi/2,np.pi,-np.pi/2])
    np.testing.assert_equal(run(call("sqrt",C),[4,-1,0,np.inf]),[2,NAN,0,NAN])

@pytest.mark.parametrize("node",[call("value_when",lit(0),COND,C),call("value_when",C,COND,C),call("count_true",C,lit(2)),call("recent_event",COND,lit(2001)),call("wilders",C,lit(0)),call("adx",C,C,C,lit(1)),call("stoch_k",C,C,C,lit(2),lit(1.5),lit(1)),call("Zig",C,lit(5))])
def test_validation(node):
    with pytest.raises(Invalid): validate_strategy(dict(name="test",semantics_version="explorer-2",entry=lit(True),exit=None,outputs={"a":node}))

def test_application_three_symbols():
    dates=[date(2025,1,2)+timedelta(days=i) for i in range(5)]
    node=call("recent_event",call("cross_above",C,call("wilders",C,lit(2))),lit(2))
    strategy=dict(name="nested",semantics_version="explorer-2",entry=node,exit=None,outputs={"w":call("wilders",C,lit(2))})
    validate_strategy(strategy)
    rows={}
    for instrument, data in [(1,[2,1,1,1,3]),(2,[3,2,1,1,1]),(3,[1,2,3,4,NAN])]:
        vals=np.asarray(data,dtype=float)
        row,diag=list(evaluate_symbol(strategy,dates,{"close":vals},dates[-1],dates[-1],Reference(),True))[0]
        rows[instrument]=(row[1],row[5],row[4]); assert diag[0][0].startswith("entry")
    screened,counts=screen_rows([3,2,1],rows,dates[-1],strategy["outputs"],"w",True)
    assert counts==dict(requested=3,passed=1,rejected=1,unavailable=1,available=2)
    assert [r[0] for r in screened]==[1,2,3]

# Every advertised NumPy function is called using the registry's typed signature.
@pytest.mark.parametrize("name",[n for n,s in registry("explorer-2").items() if s["backend"]=="numpy"])
def test_numpy_registry_dispatch(name):
    spec=registry("explorer-2")[name]
    args=[{"N":C,"B":COND,"T":C,"I":lit(2),"L":lit(1),"P":lit(2)}[t] for t in spec["arguments"]]
    node=call(name,*args)
    validate_strategy(dict(name="dispatch",semantics_version="explorer-2",entry=lit(True),exit=None,outputs={"a":node}))
    out=run(node,[1,2,3,4,5],[0,1,0,1,0])
    assert out.shape==(5,)
