"""Real PostgreSQL revision tests; use a dedicated migrated database, no worker.

This suite writes synthetic fixtures. Never point it at a shared/integrated DB.
Run from services/market-data in the service venv with MARKET_V03_DISPOSABLE_DSN.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4
import pytest

DSN=os.getenv('MARKET_V03_DISPOSABLE_DSN')
pytestmark=pytest.mark.skipif(not DSN,reason='requires dedicated migrated v0.3 PostgreSQL test DB without worker')


def test_incremental_revision_and_replay(monkeypatch):
    from market_data.repository import db, submit, persist_stage, publish
    from market_data.planned_ingest import execute_plan
    from market_data.domain import Fault, sessions
    monkeypatch.setenv('MARKET_DATABASE_URL',DSN)
    now=datetime(2024,7,5,22,tzinfo=timezone.utc)
    ticker='QA'+uuid4().hex[:10].upper()
    def head():
        with db() as c: return c.execute('SELECT revision FROM revision_head WHERE singleton').fetchone()['revision']
    def ingest(mode,start,end,close=11,key=None,clock=now):
        p=dict(provider='fixture',tickers=[ticker],start_date=start,end_date=end,mode=mode)
        row,created=submit('ingestions',uuid4(),key or str(uuid4()),p,now=clock)
        assert created
        def fetch(ts,a,b):
            return [dict(ticker=ticker,date=d,open=10,high=15,low=9,close=close if d=='2024-07-02' else 11,volume=100)
                    for d in sessions('XNYS',a,b,clock)]
        bars,scopes,q=execute_plan(row['canonical_payload']['_plan'],fixture_fetch=fetch)
        with db() as c: persist_stage(c,row['run_id'],'fixture',bars,scopes,q)
        return row,p
    def publication(run,parent):
        p=dict(ingest_run_ids=[str(run['run_id'])],expected_parent_revision=parent,allow_partial=False)
        job,_=submit('publications',uuid4(),str(uuid4()),p)
        with db() as c:
            publish(c,job['run_id'],p)
            return c.execute('SELECT result_ids,summary FROM jobs WHERE run_id=%s',(job['run_id'],)).fetchone()
    def pinned(rev):
        with db() as c:
            return c.execute('''SELECT b.session_date,b.close FROM market_read.daily_ohlcv_v1 b
                JOIN market_read.instruments_v1 i USING(instrument_id)
                WHERE ticker=%s AND b.valid_from_rev<=%s AND (b.valid_to_rev IS NULL OR %s<b.valid_to_rev)
                AND i.valid_from_rev<=%s AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev)
                ORDER BY b.session_date''',(ticker,rev,rev,rev,rev)).fetchall()
    base=head(); first,_=ingest('backfill','2024-07-01','2024-07-03')
    assert head()==base # private staging cannot move head
    r1=publication(first,base)['result_ids']['market_revision']; old=pinned(r1)
    assert len(old)==3
    key=str(uuid4()); second,logical=ingest('refresh',None,None,key=key)
    replay,created=submit('ingestions',uuid4(),key,logical,now=datetime(2024,7,8,22,tzinfo=timezone.utc))
    assert not created and replay['run_id']==second['run_id']
    assert replay['canonical_payload']['end_date']=='2024-07-05'
    with pytest.raises(Fault) as e:
        submit('ingestions',uuid4(),key,logical|{'end_date':'2024-07-03'},now=now)
    assert e.value.error['code']=='IDEMPOTENCY_CONFLICT'
    appended=publication(second,r1); r2=appended['result_ids']['market_revision']
    assert r2==r1+1 and appended['summary']['changed_bars']==1 and pinned(r1)==old and len(pinned(r2))==4
    nochange,_=ingest('refresh',None,'2024-07-05')
    assert publication(nochange,r2)['result_ids']['market_revision']==r2
    correction,_=ingest('refresh',None,'2024-07-05',close=12)
    other,_=ingest('refresh',None,'2024-07-05',close=13)
    def try_publish(run):
        try: return publication(run,r2)
        except Fault as e: return e.error['code']
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(try_publish,[correction,other]))
    assert results.count('STALE_PARENT')==1
    success=next(r for r in results if isinstance(r,dict)); r3=success['result_ids']['market_revision']
    assert success['summary']['changed_bars']==1 and r3==r2+1
    assert pinned(r1)==old and pinned(r2)[1]['close']==11 and pinned(r3)[1]['close'] in (12,13)
    with db() as c:
        n=c.execute('''SELECT count(*) AS n FROM market_private.bar_revisions b JOIN market_private.instruments i USING(instrument_id)
                       WHERE i.stable_key=%s''',('XNYS:'+ticker,)).fetchone()['n']
        assert n==5
    # Refresh pinned to r2 must not be re-published against a newer parent.
    with pytest.raises(Fault) as e: publication(other,r3)
    assert e.value.error['code']=='STALE_PARENT'
    assert head()==r3
