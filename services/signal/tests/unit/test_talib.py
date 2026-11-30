import numpy as np
import pytest
from signal_service.adapters.talib_indicators import TalibBackend
from signal_service.adapters.expression_numpy import Evaluator
from test_expressions import field,lit,call,Reference,ev

def test_frozen_golden():
    b=TalibBackend(); x=[1.,2.,3.,4.,5.,6.]
    np.testing.assert_allclose(ev(x,call("sma",field(),lit(3)),b),[np.nan,np.nan,2,3,4,5],equal_nan=True)
    np.testing.assert_allclose(ev(x,call("ema",field(),lit(3)),b),[np.nan,np.nan,2,3,4,5],equal_nan=True)
    np.testing.assert_allclose(ev(x,call("roc",field(),lit(2)),b),[np.nan,np.nan,200,100,200/3,50],equal_nan=True)
    np.testing.assert_equal(ev([5]*6,call("rsi",field(),lit(3)),b),[np.nan,np.nan,np.nan,0,0,0])
    for name,expected in [("macd_line",1),("macd_signal",1),("macd_hist",0)]:
        result=ev(list(range(1,12)),call(name,field(),lit(2),lit(4),lit(2)),b)
        np.testing.assert_allclose(result[4:],expected,atol=1e-12)
        assert np.isnan(result[:4]).all()
    for name,k in [("bollinger_upper",1),("bollinger_mid",0),("bollinger_lower",-1)]:
        result=ev(x,call(name,field(),lit(3),lit(2)),b)
        np.testing.assert_allclose(result[2:],np.arange(2,6)+k*2*np.sqrt(2/3),atol=1e-12)
    np.testing.assert_allclose(ev(x,call("atr",field(),field(),field(),lit(2)),b),[np.nan,np.nan,1,1,1,1],equal_nan=True)

def test_gap_parity_and_prefix():
    b=TalibBackend()
    expr=call("sma",field(),lit(2))
    x=[1,2,3,np.nan,5,6,7]
    np.testing.assert_allclose(ev(x,expr,b),ev(x,expr,Reference()),equal_nan=True)
    expr=call("rsi",call("sma",field(),lit(2)),lit(2))
    x=list(range(1,30))
    np.testing.assert_allclose(ev(x,expr,b)[:15],ev(x[:15],expr,b),equal_nan=True)
