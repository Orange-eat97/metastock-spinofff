"""Independent direct-library oracles; no engine-as-reference parity claim."""
import json
from pathlib import Path
from datetime import date,timedelta
import numpy as np
import pytest
import talib
from signal_service.adapters.talib_indicators import TalibBackend
from signal_service.application.evaluate import evaluate_symbol
from signal_service.domain.ast import validate_strategy

ROOT=Path(__file__).resolve().parents[2]
EXAMPLES=json.loads((ROOT/'examples/v04-uat-strategies.json').read_text())['valid_payloads']


def fixture():
    # 340 contiguous synthetic expected sessions; final MA cross is at index 339.
    close=np.r_[np.linspace(150,100,300),np.linspace(100,135,40)]
    dates=[]; d=date(2023,1,2)
    while len(dates)<len(close):
        if d.weekday()<5:dates.append(d)
        d+=timedelta(days=1)
    return dates,dict(close=close,high=close+1,low=close-1,open=close,volume=np.full(len(close),100.))


def independent(data):
    c,h,l=data['close'],data['high'],data['low']
    def ref_segment(s):
        c,h,l=s['close'],s['high'],s['low']
        line,signal,hist=talib.MACD(c,fastperiod=12,slowperiod=26,signalperiod=9)
        return dict(close=c,sma20=talib.SMA(c,timeperiod=20),sma50=talib.SMA(c,timeperiod=50),sma200=talib.SMA(c,timeperiod=200),ema20=talib.EMA(c,timeperiod=20),rsi14=talib.RSI(c,timeperiod=14),atr14=talib.ATR(h,l,c,timeperiod=14),adx14=talib.ADX(h,l,c,timeperiod=14),macd_line=line,macd_signal=signal,macd_hist=hist)
    # Independent split of valid segments, not service evaluator.
    out={k:np.full(len(c),np.nan) for k in ('close','sma20','sma50','sma200','ema20','rsi14','atr14','adx14','macd_line','macd_signal','macd_hist')}
    good=np.isfinite(c); bounds=np.flatnonzero(np.diff(np.r_[False,good,False]))
    for a,b in bounds.reshape(-1,2):
        for k,v in ref_segment({k:v[a:b] for k,v in data.items()}).items():out[k][a:b]=v
    return out


def decisions(ref):
    c=ref['close']; r=ref['rsi14']; a=ref['adx14']; s50=ref['sma50'];s200=ref['sma200']
    def compare(x,y,fn):
        return np.where(np.isfinite(x)&np.isfinite(y),fn(x,y),np.nan)
    def crosses(x,y):
        y=np.broadcast_to(y,x.shape)
        res=np.full(len(x),np.nan)
        for i in range(1,len(x)):
            if np.isfinite([x[i-1],y[i-1],x[i],y[i]]).all():res[i]=x[i-1]<=y[i-1] and x[i]>y[i]
        return res
    r_cross=crosses(r,30); recent=np.full(len(r),np.nan)
    for i in range(4,len(r)):
        window=r_cross[i-4:i+1]
        if np.isfinite(window).all():recent[i]=bool(np.any(window))
    return [compare(c,0,np.greater),compare(r,30,np.less),compare(c,s50,np.greater),crosses(s50,s200),compare(a,25,np.greater),recent,np.where(np.isfinite(r)&np.isfinite(a),(r<40)&(a>25),np.nan)]

@pytest.mark.parametrize('gap',[False,True])
def test_seven_strategies_against_direct_talib(gap):
    dates,data=fixture(); backend=TalibBackend()
    if gap:
        for v in data.values():v[280]=np.nan
    ref=independent(data); expected=decisions(ref)
    if not gap:
        assert expected[3][-1]==1 and np.nansum(expected[3])==1
        assert np.nansum(expected[5])==5
    for p,exp in zip(EXAMPLES,expected):
        validate_strategy(p)
        rows=[r for r,_ in evaluate_symbol(p,dates,data,dates[0],dates[-1],backend,True)]
        actual=np.array([np.nan if r[1] is None else float(r[1]) for r in rows])
        np.testing.assert_equal(actual,exp)
        for name in p['outputs']:
            actual=np.array([np.nan if r[5][name] is None else r[5][name] for r in rows])
            np.testing.assert_allclose(actual,ref[name],rtol=1e-10,atol=1e-10,equal_nan=True)
        prefix=[r for r,_ in evaluate_symbol(p,dates[:310],{k:v[:310] for k,v in data.items()},dates[0],dates[309],backend,True)]
        assert prefix==rows[:310]
        perturbed={k:v.copy() for k,v in data.items()}
        for k in ('open','high','low','close'):perturbed[k][310:]*=2
        actual=[r for r,_ in evaluate_symbol(p,dates,perturbed,dates[0],dates[309],backend,True)]
        assert actual==rows[:310]
