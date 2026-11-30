"""Expanded deterministic fixture through the actual S1 -> S2 -> S3 -> S4 data plane."""
from decimal import Decimal
import os,time
from uuid import uuid4

import httpx
import psycopg
import pytest


DSN=os.getenv('E2E_READER_DSN')
URLS={name:os.getenv(name.upper()+'_URL',f'http://127.0.0.1:{port}') for name,port in
      (('market',8001),('signal',8002),('backtest',8003),('evaluation',8004))}
pytestmark=pytest.mark.skipif(not DSN,reason='requires integrated QA reader DSN')
TICKERS=['V03GAP','V03PASS','V03REJECT','V03UNKNOWN','V03ZERO']


def submit(client,operation,payload):
    body={'request_id':str(uuid4()),'idempotency_key':str(uuid4()),'payload':payload}
    response=client.post('/v1/'+operation,json=body)
    assert response.status_code in (200,202),response.text
    run_id=response.json()['run_id']; deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        state=client.get('/v1/runs/'+run_id).json()
        if state['status'] in ('succeeded','failed'):
            assert state['status']=='succeeded',state
            return state
        time.sleep(.05)
    pytest.fail('job timed out: '+run_id)


def metric(conn,run,name):
    return conn.execute("SELECT value,sample_count,status,reason FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s AND metric_name=%s AND horizon_sessions=0 AND scope_key='universe'",(run,name)).fetchone()


def test_expanded_fixture_actual_services_and_eligibility():
    clients={name:httpx.Client(base_url=url,timeout=15,trust_env=False) for name,url in URLS.items()}
    try:
        head=clients['market'].get('/v1/datasets/head')
        parent=None if head.status_code==404 else head.json()['revision']
        ingest=submit(clients['market'],'ingestions',{'provider':'fixture','tickers':TICKERS,
            'start_date':'2024-07-01','end_date':'2024-07-29','mode':'backfill'})
        publication=submit(clients['market'],'publications',{'ingest_run_ids':[ingest['result_ids']['ingest_run_id']],
            'expected_parent_revision':parent,'allow_partial':False})
        revision=publication['result_ids']['market_revision']
        assert revision==1 if parent is None else revision in (parent,parent+1)
        instruments=clients['market'].get('/v1/instruments',params={'revision':revision,'limit':100}).json()['items']
        ids={row['ticker']:row['instrument_id'] for row in instruments if row['ticker'] in TICKERS}
        assert set(ids)==set(TICKERS)

        sma={'call':'sma','args':[{'field':'close'},{'literal':5}]}
        above={'call':'gt','args':[{'field':'close'},sma]}
        strategy={'name':'v03-expanded-nested','semantics_version':'explorer-2',
            'entry':{'call':'and','args':[above,{'call':'recent_event','args':[above,{'literal':5}]}]},
            'exit':None,'outputs':{'sma5':sma}}
        registered=submit(clients['signal'],'strategies',strategy)
        signals=submit(clients['signal'],'signals',{'strategy_version_id':registered['result_ids']['strategy_version_id'],
            'market_revision':revision,'instrument_ids':sorted(ids.values()),'start_date':'2024-07-01',
            'end_date':'2024-07-29','diagnostics':True})
        signal_run=signals['result_ids']['signal_run_id']
        screening=submit(clients['signal'],'screenings',{'signal_run_id':signal_run,'as_of':'2024-07-29'})
        screening_run=screening['result_ids']['screening_run_id']

        execution={'mode':'independent_long','initial_cash':'1000','quantity':10,'target_return':'0.20',
            'use_exit_signal':True,'max_holding_sessions':None,'commission_fixed':'0','commission_rate':'0',
            'slippage_bps':'0','fill_policy':'next_session_open','end_policy':'mark_to_market'}
        backtest=submit(clients['backtest'],'backtests',{'signal_run_id':signal_run,'market_revision':revision,
            'start_date':'2024-07-01','end_date':'2024-07-29','execution':execution})
        backtest_run=backtest['result_ids']['backtest_run_id']
        pack_a=submit(clients['evaluation'],'screening-evaluations',{'screening_run_id':screening_run,'metric_set_version':'metrics-1'})
        pack_b=submit(clients['evaluation'],'backtest-evaluations',{'backtest_run_id':backtest_run,'metric_set_version':'metrics-1'})
        pack_c=submit(clients['evaluation'],'forward-evaluations',{'signal_run_id':signal_run,'metric_set_version':'metrics-1',
            'start_date':'2024-07-01','end_date':'2024-07-29','horizons':[1,5],'baseline':False})

        with psycopg.connect(DSN) as conn:
            statuses={ticker:conn.execute('SELECT status FROM signal_read.screening_results_v1 WHERE screening_run_id=%s AND instrument_id=%s',(screening_run,id_)).fetchone()[0] for ticker,id_ in ids.items()}
            assert statuses=={'V03PASS':'passed','V03REJECT':'rejected','V03ZERO':'passed','V03UNKNOWN':'passed','V03GAP':'unavailable'}
            results={ticker:conn.execute('SELECT status,reason,initial_cash,final_equity FROM backtest_read.instrument_results_v1 WHERE backtest_run_id=%s AND instrument_id=%s',(backtest_run,id_)).fetchone() for ticker,id_ in ids.items()}
            assert results['V03PASS'][0]=='succeeded' and results['V03REJECT'][0]=='succeeded'
            assert results['V03GAP'][:2]==('unavailable','MISSING_SESSION')
            assert results['V03ZERO'][:2]==('unavailable','ZERO_VOLUME_UNSUPPORTED')
            assert results['V03UNKNOWN'][:2]==('unavailable','ACTION_COVERAGE_UNKNOWN')
            aid=pack_a['result_ids']['evaluation_run_id']
            assert metric(conn,aid,'requested_count')[0]==Decimal(5)
            assert metric(conn,aid,'passed_count')[0]==Decimal(3)
            assert metric(conn,aid,'coverage')[0]==0.8
            assert metric(conn,aid,'match_rate')[0]==0.75
            assert metric(conn,aid,'universe_match_rate')[0]==0.6
            assert conn.execute('SELECT count(*) FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s',(pack_b['result_ids']['evaluation_run_id'],)).fetchone()[0]>0
            reasons={r[0] for r in conn.execute('SELECT DISTINCT reason FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s AND status<>%s',(pack_c['result_ids']['evaluation_run_id'],'available')) if r[0]}
            assert {'unknown_action_coverage','zero_volume_entry','missing_or_invalid_bar'}<=reasons
    finally:
        for client in clients.values(): client.close()
