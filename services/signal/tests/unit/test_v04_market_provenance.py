from datetime import date, datetime, timezone
import numpy as np
import pytest
from signal_service.adapters.market_sql import MarketSQL
from signal_service.application.provenance import market_provenance, signal_warnings
from signal_service.application.evaluate import evaluate_symbol
from signal_service.application.screen import screen_rows
from signal_service.domain.errors import ServiceError
from test_expressions import field, lit, call, Reference, strategy

DAYS = [date(2025,1,d) for d in (6,7,8,9)]
BASIS='vendor_reported_unverified'
WARN=['UNKNOWN_ACTION_COVERAGE','RETROSPECTIVE','REPORTED_CORPORATE_ACTIONS','PROVISIONAL_TICKER_IDENTITY']

class Result(list):
    def fetchone(self): return self[0] if self else None
    def fetchall(self): return list(self)

class PublishedFixture:
    """Query-shaped stand-in; no assertion of PostgreSQL execution."""
    def __init__(self, mismatch=None): self.mismatch=mismatch
    def execute(self, sql, args):
        if 'published_datasets_v1' in sql: return Result([(datetime(2025,1,10,tzinfo=timezone.utc),'clean')])
        if 'instruments_v1' in sql:
            assert args[1:]==(3,3)
            return Result([(i,'XNYS' if i==11 else 'XNAS',DAYS[0],None,'USD','equity') for i in args[0]])
        if 'coverage_v1' in sql:
            assert args[0]==3
            return Result([(i,DAYS[0],DAYS[-1],BASIS,'verified',WARN if i==11 else ['UNKNOWN_ACTION_COVERAGE','MISSING_SESSIONS'] if i==13 else [],'unknown','yahoo') for i in args[1]])
        if 'sessions_v1' in sql:
            assert args[-2:]==(3,3)
            if 'SELECT 1' in sql: return Result([(1,)] if args[1] in DAYS else [])
            assert set(args[0])=={'XNYS','XNAS'}
            return Result([(e,d) for e in args[0] for d in DAYS if args[1]<=d<=args[2]])
        if 'daily_ohlcv_v1' in sql:
            assert 'price_basis,source' in sql and args[-2:]==(3,3)
            result=[]
            for i,prices in [(11,[100,50,51,52]),(12,[30,29,28,27]),(13,[70,71,None,72])]:
                for j,p in enumerate(prices):
                    if i in args[0] and p is not None and args[1]<=DAYS[j]<=args[2]:
                        basis,source=BASIS,'yahoo'
                        if i==11 and j==1:
                            if self.mismatch=='source':source='fixture'
                            if self.mismatch=='basis':basis='raw_verified'
                        result.append((i,DAYS[j],p,p,p,p,0 if i==11 and j==2 else 100,basis,source))
            return Result(result)
        raise AssertionError(sql)


def test_supplied_prices_gaps_zero_volume_and_screen():
    m=MarketSQL(PublishedFixture()); ids=[11,12,13]
    info=m.check(3,ids); basis={str(i):info['coverage'][i][2] for i in ids}
    assert set(WARN)<=set(signal_warnings(info,basis))
    assert len(signal_warnings(info,basis))==len(set(signal_warnings(info,basis)))
    assert market_provenance(info,11)==dict(source='yahoo',action_coverage='unknown',calendar_status='verified',upstream_warnings=WARN)
    s=strategy(call('gt',field(),call('sma',field(),lit(2))),close=field(),volume=field('volume'),sma2=call('sma',field(),lit(2)))
    rows={}
    for i,dates,fields in next(m.batches(3,ids,DAYS[0],DAYS[-1],info)):
        full=[row for row,_ in evaluate_symbol(s,dates,fields,DAYS[0],DAYS[-1],Reference(),True)]
        if i==11:
            assert fields['close'].tolist()==[100,50,51,52]
            assert full[1][5]['sma2']==75 and full[1][1] is False
            assert full[2][5]['volume']==0 and full[2][1] is True
        if i==13:
            assert np.isnan(fields['close'][2]); assert full[2][4]=='missing_bar'; assert full[3][4]=='warmup'
        rows[i]=(full[-1][1],full[-1][5],full[-1][4])
    result,counts=screen_rows(ids,rows,DAYS[-1],s['outputs'])
    assert [r[2] for r in result]==['passed','rejected','unavailable']
    assert counts['available']==2
    assert m.exact_session(3,['XNYS','XNAS'],DAYS[-1],info['published_at'])
    assert not m.exact_session(3,['XNYS','XNAS'],date(2025,1,11),info['published_at'])

@pytest.mark.parametrize('mismatch',['source','basis'])
def test_mixed_series_rejected(mismatch):
    m=MarketSQL(PublishedFixture(mismatch))
    with pytest.raises(ServiceError) as e: list(m.batches(3,[11,12,13],DAYS[0],DAYS[-1]))
    assert e.value.body['code']=='INCONSISTENT_MARKET_DATA'
