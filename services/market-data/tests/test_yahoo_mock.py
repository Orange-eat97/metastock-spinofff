from datetime import datetime, timezone
import pandas as pd
import pytest
from market_data.domain import Fault
from market_data.providers import yahoo_result

NOW=datetime(2024,7,5,22,tzinfo=timezone.utc)
META=dict(symbol='TEST',exchangeName='NYQ',currency='USD',instrumentType='EQUITY',exchangeTimezoneName='America/New_York')


def frame():
    return pd.DataFrame(dict(Open=[10,11],High=[12,12],Low=[9,10],Close=[11,12],Volume=[10,20],Dividends=[0,0],**{'Stock Splits':[0,0],'Adj Close':[1,2]}),index=pd.DatetimeIndex(['2024-07-02','2024-07-03'],tz='America/New_York'))


def call(data=None,meta=None,**kw):
    calls=[]
    class Fake:
        history_metadata=META if meta is None else meta
        def history(self,**kwargs):
            calls.append(kwargs)
            return frame() if data is None else data
    return yahoo_result('TEST','2024-07-02','2024-07-03',ticker_factory=lambda _:Fake(),now=NOW,**kw),calls


def test_flags_inclusive_range_basis():
    r,c=call()
    assert c==[dict(start='2024-07-02',end='2024-07-04',interval='1d',actions=True,auto_adjust=False,back_adjust=False,repair=False,prepost=False,timeout=15,raise_errors=True)]
    assert r.rows[0]['close']==11 and r.basis=='vendor_reported_unverified'
    assert 'UNKNOWN_ACTION_COVERAGE' in r.warnings and r.metadata['exchangeName']=='NYQ'


@pytest.mark.parametrize('data,meta,code',[
    (frame().iloc[:0],None,'PROVIDER_NO_DATA'),
    (frame().iloc[:1],None,'PROVIDER_PARTIAL'),
    (frame().drop(columns=['Dividends']),None,'PROVIDER_SCHEMA'),
    (frame().assign(Dividends=[0,1]),None,'ACTION_RECONCILIATION_REQUIRED'),
    (frame().assign(**{'Stock Splits':[0,2]}),None,'ACTION_RECONCILIATION_REQUIRED'),
    (frame().assign(Dividends=[0,float('nan')]),None,'PROVIDER_SCHEMA'),
    (None,META|{'exchangeName':'PCX'},'UNSUPPORTED_IDENTITY'),
    (None,META|{'symbol':'OTHER'},'UNSUPPORTED_IDENTITY'),
    (None,META|{'currency':'CAD'},'UNSUPPORTED_IDENTITY'),
    (frame().set_axis(pd.DatetimeIndex(['2024-07-02','2024-07-04'],tz='America/New_York')),None,'INVALID_SESSION'),
    (frame().set_axis(pd.DatetimeIndex(['2024-07-02','2024-07-03'])),None,'PROVIDER_SCHEMA'),
])
def test_refusals(data,meta,code):
    with pytest.raises(Fault) as e: call(data,meta)
    assert e.value.error['code']==code


def test_retry_transient_and_rate_limit():
    calls=[]; sleeps=[]
    class Fake:
        history_metadata=META
        def history(self,**kw):
            calls.append(kw)
            if len(calls)<3: raise TimeoutError()
            return frame()
    r=yahoo_result('TEST','2024-07-02','2024-07-03',ticker_factory=lambda _:Fake(),now=NOW,sleep=sleeps.append)
    assert len(calls)==3 and sleeps==[1,2] and len(r.rows)==2
    calls.clear(); sleeps.clear()
    class YFRateLimitError(Exception): pass
    class Limited:
        def history(self,**kw): calls.append(kw); raise YFRateLimitError()
    with pytest.raises(Fault) as e:
        yahoo_result('TEST','2024-07-02','2024-07-03',ticker_factory=lambda _:Limited(),now=NOW,sleep=sleeps.append)
    assert e.value.error['code']=='PROVIDER_RATE_LIMIT' and len(calls)==1 and not sleeps
