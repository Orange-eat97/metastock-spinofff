"""Real disposable signal_test only, with market_fixture.sql loaded by admin."""
import json
import os
import threading
import time
from pathlib import Path
from uuid import uuid4
import psycopg
import pytest
from signal_service.adapters.postgres import Postgres
from signal_service.adapters.talib_indicators import TalibBackend
from signal_service.api.models import Strategy
from signal_service.domain.strategy import strategy_hash

DSN=os.getenv('SIGNAL_TEST_RUNTIME_DSN'); CONSUMER=os.getenv('SIGNAL_TEST_CONSUMER_DSN')
pytestmark=pytest.mark.skipif(not DSN or not CONSUMER,reason='requires disposable S2 database')
ROOT=Path(__file__).resolve().parents[2]


def test_v04_provenance_and_revision_replay():
    with psycopg.connect(DSN,autocommit=True) as conn:
        assert conn.execute('SELECT current_user,current_database()').fetchone()==('signal_runtime','signal_test')
        repo=Postgres(conn); stop=threading.Event()
        def work():
            with psycopg.connect(DSN,autocommit=True) as c:
                assert c.execute('SELECT current_user,current_database()').fetchone()==('signal_runtime','signal_test')
                Postgres(c,TalibBackend()).work(stop)
        thread=threading.Thread(target=work,daemon=True);thread.start()
        def submit(op,p,expected='succeeded'):
            key=str(uuid4()); job=repo.submit(op,uuid4(),key,p)[0]
            for _ in range(400):
                result=repo.get(job['run_id'])
                if result['status'] in ('succeeded','failed'):
                    assert result['status']==expected,result
                    assert repo.by_key(op,key)['run_id']==job['run_id']
                    return result
                time.sleep(.05)
            pytest.fail('job timed out')
        def register(p):
            p=Strategy.model_validate(p).model_dump(mode='json')
            result=submit('strategies',p); v=result['result_ids']['strategy_version_id']
            assert repo.strategy(v)['strategy_hash']==strategy_hash(p)
            return v
        try:
            for p in json.loads((ROOT/'examples/v04-uat-strategies.json').read_text())['valid_payloads']:
                register(p)
            close={'field':'close'}; sma={'call':'sma','args':[close,{'literal':2}]}
            v=register(dict(name='v04 supplied prices',semantics_version='explorer-2',entry={'call':'gt','args':[close,sma]},outputs={'close':close,'sma2':sma,'volume':{'field':'volume'}}))
            q=dict(strategy_version_id=v,market_revision=3,instrument_ids=[11,12,13],start_date='2025-01-06',end_date='2025-01-09',diagnostics=True)
            old=submit('signals',q); old_id=old['result_ids']['signal_run_id']
            new=submit('signals',{**q,'market_revision':4})['result_ids']['signal_run_id']
            replay=submit('signals',q)['result_ids']['signal_run_id']
            def rows(r):return conn.execute('SELECT instrument_id,session_date,entry_signal,reason,outputs FROM signal_read.signals_v1 WHERE signal_run_id=%s ORDER BY instrument_id,session_date',(r,)).fetchall()
            original=rows(old_id); assert original==rows(replay); assert original!=rows(new)
            assert [r[4]['close'] for r in original if r[0]==11]==[100,50,51,52]
            assert [r[4]['volume'] for r in original if r[0]==11]==[100,100,0,100]
            assert [r[2] for r in original if r[0]==13]==[None,True,None,None]
            required={'REPORTED_CORPORATE_ACTIONS','UNKNOWN_ACTION_COVERAGE','RETROSPECTIVE','PROVISIONAL_TICKER_IDENTITY'}
            assert required<=set(old['warnings'])
            screening=submit('screenings',dict(signal_run_id=old_id,as_of='2025-01-09',sort_output=None,descending=False))
            assert required<=set(screening['warnings'])
            with psycopg.connect(CONSUMER,autocommit=True) as consumer:
                assert consumer.execute('SELECT current_user,current_database()').fetchone()==('evaluation_runtime','signal_test')
                basis,cov,warnings=consumer.execute('SELECT input_basis,coverage,warnings FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s',(old_id,)).fetchone()
                assert basis=={str(i):'vendor_reported_unverified' for i in q['instrument_ids']}
                assert required<=set(warnings)
                assert cov['11']['market']['source']=='yahoo' and cov['11']['market']['action_coverage']=='unknown'
                assert required<=set(cov['11']['market']['upstream_warnings'])
                assert consumer.execute('SELECT instrument_id,status FROM signal_read.screening_results_v1 WHERE screening_run_id=%s ORDER BY instrument_id',(screening['result_ids']['screening_run_id'],)).fetchall()==[(11,'passed'),(12,'rejected'),(13,'unavailable')]
            for instrument in [14,15]:
                bad=submit('signals',{**q,'market_revision':5,'instrument_ids':[instrument]},'failed')
                assert bad['error']['code']=='INCONSISTENT_MARKET_DATA'
                assert conn.execute('SELECT count(*) FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s',(bad['run_id'],)).fetchone()[0]==0
        finally:
            stop.set(); thread.join(10); assert not thread.is_alive()
