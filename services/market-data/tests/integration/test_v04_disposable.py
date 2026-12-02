"""Synthetic Yahoo publication/immutability tests. Requires a dedicated migrated
MARKET_V03_DISPOSABLE_DSN, no live worker, no real provider/network calls.
Never use a live UAT/production database. Use market_runtime.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from uuid import uuid4
import pandas as pd
import pytest

DSN=os.getenv('MARKET_V03_DISPOSABLE_DSN')
pytestmark=pytest.mark.skipif(not DSN, reason='requires dedicated migrated PostgreSQL database without worker')
NOW=datetime(2024,8,20,22,tzinfo=timezone.utc)
START,END='2024-07-01','2024-08-12'
FLAG='REPORTED_CORPORATE_ACTIONS'


def test_yahoo_policy_and_multiexchange_publication(monkeypatch):
    from market_data.repository import db,submit,persist_stage,publish
    from market_data.domain import Fault,sessions,digest
    from market_data.planned_ingest import execute_plan
    from market_data.providers import yahoo_result
    monkeypatch.setenv('MARKET_DATABASE_URL',DSN)
    ny, nas='NY'+uuid4().hex[:10].upper(), 'NA'+uuid4().hex[:10].upper()
    syms=sorted([ny,nas])
    def head():
        with db() as c: return c.execute('SELECT revision FROM revision_head WHERE singleton').fetchone()['revision']
    def logical(end=END,mode='backfill',policy=None,symbols=None):
        p=dict(provider='yahoo',tickers=symbols or syms,start_date=START,end_date=end,mode=mode)
        return p if policy is None else p|{'action_policy':policy}
    def fetch_factory(*, events=False, changed=False, drift=False):
        def fetch(t,a,b,now,**kwargs):
            days=list(sessions('XNYS',a,b,now))
            df=pd.DataFrame(dict(Open=10.,High=13.,Low=9.,Close=11.,Volume=100,
                                 Dividends=0.,**{'Stock Splits':0.}),index=pd.DatetimeIndex(days,tz='America/New_York'))
            if events and START in days and t==ny:
                df.loc[pd.Timestamp(START,tz='America/New_York'),'Dividends']=0.5
                df.loc[pd.Timestamp(START,tz='America/New_York'),'Stock Splits']=2
            if changed and t==ny: df.iloc[0,df.columns.get_loc('Close')]=12.
            class Fake:
                history_metadata=dict(symbol=t,exchangeName='NYQ' if t==ny or drift else 'NMS',
                                      currency='USD',instrumentType='EQUITY',exchangeTimezoneName='America/New_York')
                def history(self,**kw): return df
            return yahoo_result(t,a,b,ticker_factory=lambda _:Fake(),now=now,**kwargs)
        return fetch
    def ingest(p, key=None, **options):
        row,created=submit('ingestions',uuid4(),key or str(uuid4()),p,now=NOW)
        assert created
        bars,scopes,report=execute_plan(row['canonical_payload']['_plan'],yahoo_fetch=fetch_factory(**options))
        with db() as c:
            persist_stage(c,row['run_id'],'yahoo',bars,scopes,report)
        return row
    def publication(row,parent,partial=False):
        p=dict(ingest_run_ids=[str(row['run_id'])],expected_parent_revision=parent,allow_partial=partial)
        job,_=submit('publications',uuid4(),str(uuid4()),p)
        with db() as c:
            publish(c,job['run_id'],p)
            return c.execute('SELECT result_ids,summary,warnings FROM jobs WHERE run_id=%s',(job['run_id'],)).fetchone()
    def pinned(rev):
        with db() as c:
            return c.execute('''SELECT i.ticker,i.exchange,b.session_date,b.close,b.volume,b.price_basis
                FROM market_read.daily_ohlcv_v1 b JOIN market_read.instruments_v1 i USING(instrument_id)
                WHERE i.ticker=ANY(%s) AND b.valid_from_rev<=%s AND (b.valid_to_rev IS NULL OR %s<b.valid_to_rev)
                AND i.valid_from_rev<=%s AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev)
                ORDER BY i.ticker,b.session_date''',(syms,rev,rev,rev,rev)).fetchall()
    def coverage(rev):
        with db() as c:
            return {r['ticker']:r for r in c.execute('''SELECT i.ticker,i.exchange,c.* FROM market_read.coverage_v1 c
                JOIN market_read.instruments_v1 i USING(instrument_id) WHERE c.revision=%s AND i.ticker=ANY(%s)
                AND i.valid_from_rev<=%s AND (i.valid_to_rev IS NULL OR %s<i.valid_to_rev)''',(rev,syms,rev,rev))}
    base=head()
    with pytest.raises(Fault) as refused: ingest(logical(),events=True)
    assert refused.value.error['details']['reason']=='reported_action_policy_refusal' and head()==base
    strict=ingest(logical()); r1=publication(strict,base)['result_ids']['market_revision']
    original=pinned(r1); assert len(original)==60
    cov=coverage(r1)
    assert cov[ny]['exchange']=='XNYS' and cov[nas]['exchange']=='XNAS'
    assert all(x['action_coverage']=='unknown' and x['present_count']==30 and x['missing_count']==0 for x in cov.values())
    assert all(FLAG not in x['warnings'] for x in cov.values())
    with db() as c:
        assert {r['exchange'] for r in c.execute('''SELECT exchange FROM market_read.sessions_v1 WHERE session_date=%s
            AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev)''',(START,r1,r1))} >= {'XNYS','XNAS'}
        mappings=c.execute('SELECT external_symbol,exchange FROM provider_mappings WHERE source=%s AND external_symbol=ANY(%s)',('yahoo',syms)).fetchall()
        assert {r['external_symbol']:r['exchange'] for r in mappings}=={ny:'XNYS',nas:'XNAS'}
    key=str(uuid4()); p=logical(policy='allow_reported'); relaxed=ingest(p,key,events=True)
    assert head()==r1
    replay,created=submit('ingestions',uuid4(),key,p,now=datetime(2024,8,21,22,tzinfo=timezone.utc))
    assert not created and replay['run_id']==relaxed['run_id']
    assert replay['request_hash']==digest(p) and replay['summary']['reported_actions']['total']==2
    assert FLAG in replay['warnings']
    with pytest.raises(Fault) as conflict: submit('ingestions',uuid4(),key,logical(),now=NOW)
    assert conflict.value.error['code']=='IDEMPOTENCY_CONFLICT'
    changed_quality=publication(relaxed,r1); r2=changed_quality['result_ids']['market_revision']
    assert r2==r1+1 and changed_quality['summary']['changed_bars']==0
    assert FLAG in changed_quality['warnings'] and FLAG in coverage(r2)[ny]['warnings']
    assert FLAG not in coverage(r2)[nas]['warnings'] and FLAG not in coverage(r1)[ny]['warnings']
    assert pinned(r2)==original==pinned(r1)
    assert publication(ingest(p,events=True),r2)['result_ids']['market_revision']==r2
    # An event-free trailing window does not erase historical diagnostics.
    refresh=logical(end='2024-08-13',mode='refresh',policy='allow_reported')
    appended=publication(ingest(refresh),r2); r3=appended['result_ids']['market_revision']
    assert r3==r2+1 and appended['summary']['added_bars']==2
    assert FLAG in appended['warnings'] and FLAG in coverage(r3)[ny]['warnings']
    assert len(pinned(r3))==62 and pinned(r1)==original
    assert publication(ingest(refresh),r3)['result_ids']['market_revision']==r3
    with pytest.raises(Fault) as drift: ingest(refresh,drift=True)
    assert drift.value.error['code']=='PROVIDER_IDENTITY_MISMATCH' and head()==r3
    with pytest.raises(Fault) as correction:
        publication(ingest(refresh,changed=True),r3,partial=True)
    assert correction.value.error['code']=='ACTION_RECONCILIATION_REQUIRED'
    assert correction.value.error['details']['reason']=='historical_hash_changed' and head()==r3
    with db() as c:
        assert c.execute('''SELECT count(*) AS n FROM market_read.corporate_actions_v1 a JOIN market_read.instruments_v1 i USING(instrument_id)
                             WHERE i.ticker=ANY(%s)''',(syms,)).fetchone()['n']==0
        assert c.execute('''SELECT count(*) AS n FROM market_private.bar_revisions b JOIN market_private.instruments i USING(instrument_id)
                             WHERE stable_key=ANY(%s)''',([f'XNYS:{ny}',f'XNAS:{nas}'],)).fetchone()['n']==62
        provenance=c.execute('SELECT provenance FROM market_read.published_datasets_v1 WHERE revision=%s',(r3,)).fetchone()['provenance']
        assert FLAG in provenance['warnings']
    next_p=logical(end='2024-08-14',mode='refresh',policy='allow_reported')
    candidates=[ingest(next_p),ingest(next_p)]
    def attempt(row):
        try: return publication(row,r3)
        except Fault as exc: return exc.error['code']
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(attempt,candidates))
    assert results.count('STALE_PARENT')==1
    success=next(x for x in results if isinstance(x,dict))
    assert success['result_ids']['market_revision']==r3+1 and head()==r3+1
    assert len(pinned(r3+1))==64 and pinned(r1)==original
