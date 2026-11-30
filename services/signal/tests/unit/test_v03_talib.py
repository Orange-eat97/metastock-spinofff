"""Adapter parity, not a claim of MetaStock numerical equivalence."""
import numpy as np
import pytest
import talib
from talib import abstract
from signal_service.adapters.talib_indicators import TalibBackend
from signal_service.adapters.expression_numpy import Evaluator, lookback
from signal_service.domain.function_spec import registry
from signal_service.domain.ast import validate_strategy
from test_expressions import field, lit, call

C,H,L=field(),field('high'),field('low')
N=5
# Explicit allowlist of reference calls and their argument order; no user dispatch.
CASES={
    'sma':([C,lit(N)], 'SMA', {'timeperiod':N}, None),
    'ema':([C,lit(N)], 'EMA', {'timeperiod':N}, None),
    'rsi':([C,lit(N)], 'RSI', {'timeperiod':N}, None),
    'roc':([C,lit(N)], 'ROC', {'timeperiod':N}, None),
    'rolling_min':([C,lit(N)], 'MIN', {'timeperiod':N}, None),
    'rolling_max':([C,lit(N)], 'MAX', {'timeperiod':N}, None),
    'rolling_sum':([C,lit(N)], 'SUM', {'timeperiod':N}, None),
    'rolling_std':([C,lit(N)], 'STDDEV', {'timeperiod':N,'nbdev':1.0}, None),
    'atr':([H,L,C,lit(N)], 'ATR', {'timeperiod':N}, None),
    'wma':([C,lit(N)], 'WMA', {'timeperiod':N}, None),
    'trima':([C,lit(N)], 'TRIMA', {'timeperiod':N}, None),
    'variance':([C,lit(N)], 'VAR', {'timeperiod':N,'nbdev':1.0}, None),
    'adx':([H,L,C,lit(N)], 'ADX', {'timeperiod':N}, None),
    'plus_di':([H,L,C,lit(N)], 'PLUS_DI', {'timeperiod':N}, None),
    'minus_di':([H,L,C,lit(N)], 'MINUS_DI', {'timeperiod':N}, None),
    'aroon_up':([H,L,lit(N)], 'AROON', {'timeperiod':N}, 1),
    'aroon_down':([H,L,lit(N)], 'AROON', {'timeperiod':N}, 0),
    'stoch_k':([H,L,C,lit(N),lit(3),lit(2)], 'STOCH', {'fastk_period':N,'slowk_period':3,'slowk_matype':0,'slowd_period':2,'slowd_matype':0}, 0),
    'stoch_d':([H,L,C,lit(N),lit(3),lit(2)], 'STOCH', {'fastk_period':N,'slowk_period':3,'slowk_matype':0,'slowd_period':2,'slowd_matype':0}, 1),
    'willr':([H,L,C,lit(N)], 'WILLR', {'timeperiod':N}, None),
    'typical':([H,L,C], 'TYPPRICE', {}, None),
}
for i, name in enumerate(('macd_line','macd_signal','macd_hist')):
    CASES[name]=([C,lit(3),lit(7),lit(4)],'MACD',{'fastperiod':3,'slowperiod':7,'signalperiod':4},i)
for i, name in enumerate(('bollinger_upper','bollinger_mid','bollinger_lower')):
    CASES[name]=([C,lit(N),lit(2)],'BBANDS',{'timeperiod':N,'nbdevup':2.0,'nbdevdn':2.0,'matype':0},i)

# The reference function map is fixed in this test, not exposed to AST inputs.
REF={name:fn for name,fn in [('SMA',talib.SMA),('EMA',talib.EMA),('RSI',talib.RSI),('ROC',talib.ROC),('MIN',talib.MIN),('MAX',talib.MAX),('SUM',talib.SUM),('STDDEV',talib.STDDEV),('ATR',talib.ATR),('WMA',talib.WMA),('TRIMA',talib.TRIMA),('VAR',talib.VAR),('ADX',talib.ADX),('PLUS_DI',talib.PLUS_DI),('MINUS_DI',talib.MINUS_DI),('AROON',talib.AROON),('STOCH',talib.STOCH),('WILLR',talib.WILLR),('TYPPRICE',talib.TYPPRICE),('MACD',talib.MACD),('BBANDS',talib.BBANDS)]}

def fields(n=120):
    t=np.arange(n,dtype=float); c=50+t/10+3*np.sin(t/3)
    return {'close':c,'high':c+1+.1*np.cos(t),'low':c-1,'open':c-.2,'volume':100+t}

def evaluate(name,args,data):
    return Evaluator(data,TalibBackend(),'explorer-2').evaluate(call(name,*args),'out')

def reference(case,data):
    args,kernel,kw,index=case
    actual=REF[kernel](*[data[a['field']] for a in args if 'field' in a],**kw)
    return actual if index is None else actual[index]

def test_registry_coverage():
    assert set(CASES)=={n for n,s in registry('explorer-2').items() if s['backend']=='talib'}

@pytest.mark.parametrize('name',sorted(CASES))
def test_wrapper_parity(name):
    args,kernel,kw,index=CASES[name]; data=fields(); b=TalibBackend()
    validate_strategy(dict(name='parity',semantics_version='explorer-2',entry=lit(True),exit=None,outputs={'x':call(name,*args)}))
    ref=reference(CASES[name],data)
    f=abstract.Function(kernel); f.set_parameters(kw)
    lb=lookback(name,[a['literal'] for a in args if 'literal' in a])
    assert lb==f.lookback
    out=evaluate(name,args,data)
    np.testing.assert_allclose(out.values,ref,atol=1e-12,rtol=1e-12,equal_nan=True)
    assert out.values.shape==(120,)
    assert np.isnan(out.values[:lb]).all()
    assert (out.reason[:lb]==1).all()
    truncated={k:v[:60] for k,v in data.items()}
    np.testing.assert_allclose(evaluate(name,args,truncated).values,ref[:60],atol=1e-12,rtol=1e-12,equal_nan=True)
    modified={k:v.copy() for k,v in data.items()}
    for k in ('open','high','low','close'): modified[k][60:]*=1.5
    np.testing.assert_allclose(evaluate(name,args,modified).values[:60],ref[:60],atol=1e-12,rtol=1e-12,equal_nan=True)
    gap={k:v.copy() for k,v in data.items()}
    for v in gap.values(): v[60]=np.nan
    expected=np.r_[reference(CASES[name],{k:v[:60] for k,v in data.items()}),np.nan,reference(CASES[name],{k:v[61:] for k,v in data.items()})]
    np.testing.assert_allclose(evaluate(name,args,gap).values,expected,atol=1e-12,rtol=1e-12,equal_nan=True)

def test_hand_oracles():
    d={'close':np.array([11.,12.,13.]),'high':np.array([12.,13.,14.]),'low':np.array([9.,10.,11.])}
    np.testing.assert_allclose(evaluate('typical',[H,L,C],d).values,[32/3,35/3,38/3])
    np.testing.assert_allclose(evaluate('variance',[C,lit(3)],d).values,[np.nan,np.nan,2/3])
    np.testing.assert_allclose(evaluate('rolling_std',[C,lit(3)],d).values,[np.nan,np.nan,np.sqrt(2/3)])
    np.testing.assert_allclose(evaluate('wma',[C,lit(3)],d).values,[np.nan,np.nan,74/6])
    np.testing.assert_allclose(evaluate('trima',[C,lit(3)],d).values,[np.nan,np.nan,12])
    np.testing.assert_equal(evaluate('variance',[C,lit(1)],d).values,[0,0,0])
    data={'close':np.array([3.,8.,2.,5.])}
    np.testing.assert_equal(evaluate('rolling_max',[C,lit(2)],data).values,[np.nan,8,8,5])
    data={'close':np.array([10.,12.,0.,2.])}
    np.testing.assert_allclose(evaluate('roc',[C,lit(1)],data).values,[np.nan,20.,-100.,np.nan],atol=1e-12)

def test_flat_zero_range_and_boundary():
    d={k:np.full(40,10.) for k in ('close','high','low','open')}
    for name,args in [('willr',[H,L,C,lit(2)]),('stoch_k',[H,L,C,lit(2),lit(1),lit(1)]),('stoch_d',[H,L,C,lit(2),lit(1),lit(1)]),('adx',[H,L,C,lit(2)]),('plus_di',[H,L,C,lit(2)]),('minus_di',[H,L,C,lit(2)])]:
        x=evaluate(name,args,d).values
        assert np.isfinite(x[-1]) and x[-1]==0
    assert np.isnan(evaluate('adx',[H,L,C,lit(2000)],d).values).all()
