"""Requires the existing isolated S2 fixture and roles; never use integrated DB."""
import os
import threading
import time
from uuid import uuid4
import psycopg
import pytest
from signal_service.adapters.postgres import Postgres
from signal_service.adapters.talib_indicators import TalibBackend
from signal_service.domain.strategy import strategy_hash

DSN=os.getenv('SIGNAL_TEST_RUNTIME_DSN')
CONSUMER=os.getenv('SIGNAL_TEST_CONSUMER_DSN')
pytestmark=pytest.mark.skipif(not DSN or not CONSUMER,reason='requires disposable S2 database')


def field(name): return {'field':name}
def lit(value): return {'literal':value}
def call(name,*args): return {'call':name,'args':list(args)}


def test_mixed_versions_after_worker_restart():
    with psycopg.connect(DSN,autocommit=True) as conn:
        assert conn.execute('SELECT current_user,current_database()').fetchone()==('signal_runtime','signal_test')
        repo=Postgres(conn)
        def start_worker():
            stop=threading.Event()
            def work():
                with psycopg.connect(DSN,autocommit=True) as c:
                    Postgres(c,TalibBackend()).work(stop)
            thread=threading.Thread(target=work,daemon=True); thread.start()
            return stop,thread
        def shutdown(worker):
            worker[0].set(); worker[1].join(10); assert not worker[1].is_alive()
        def submit(op,p):
            job=repo.submit(op,uuid4(),str(uuid4()),p)[0]
            for _ in range(200):
                r=repo.get(job['run_id'])
                if r['status'] in ('succeeded','failed'):
                    assert r['status']=='succeeded',r
                    return r['result_ids']
                time.sleep(.05)
            pytest.fail('job timed out')
        def register(p): return submit('strategies',p)['strategy_version_id']
        def signal(version,revision=1):
            return submit('signals',dict(strategy_version_id=version,market_revision=revision,instrument_ids=[1,2,3],start_date='2025-01-03',end_date='2025-01-03',diagnostics=True))['signal_run_id']
        def rows(run):
            return conn.execute('SELECT instrument_id,entry_signal,exit_signal,data_status,reason,outputs FROM signal_read.signals_v1 WHERE signal_run_id=%s ORDER BY instrument_id',(run,)).fetchall()
        c=field('close'); v1=dict(name='v1 replay',strategy_id=None,semantics_version='explorer-1',entry=call('gt',c,lit(10)),exit=None,outputs={'close':c})
        typ=call('typical',field('high'),field('low'),c)
        event=call('gt',typ,lit(10))
        v2=dict(name='v2 nested',strategy_id=None,semantics_version='explorer-2',entry=call('recent_event',event,lit(1)),exit=None,outputs={'typical':typ,'event_value':call('value_when',lit(1),event,typ)})
        worker=start_worker()
        try:
            old_version=register(v1); old_run=signal(old_version); old_rows=rows(old_run)
            assert [r[1] for r in old_rows]==[True,False,None]
            assert repo.strategy(old_version)['strategy_hash']==strategy_hash(v1)
            new_version=register(v2); new_run=signal(new_version)
            assert [r[1] for r in rows(new_run)]==[True,False,None]
            assert [r[5]['event_value'] for r in rows(new_run)]==[12.0,None,None]
            assert [r[1] for r in rows(signal(new_version,2))]==[False,False,None]
            screening=submit('screenings',dict(signal_run_id=new_run,as_of='2025-01-03',sort_output='typical',descending=True))['screening_run_id']
            assert conn.execute('SELECT instrument_id,status FROM signal_read.screening_results_v1 WHERE screening_run_id=%s ORDER BY sort_rank',(screening,)).fetchall()==[(1,'passed'),(2,'rejected'),(3,'unavailable')]
            assert conn.execute('SELECT semantics_version FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s',(new_run,)).fetchone()==('explorer-2',)
            assert conn.execute('SELECT count(*) FROM signal_read.condition_results_v1 WHERE signal_run_id=%s',(new_run,)).fetchone()[0]>3
        finally: shutdown(worker)
        worker=start_worker()
        try:
            assert rows(signal(old_version))==old_rows==rows(old_run)
            assert repo.strategy(old_version)['strategy_hash']==strategy_hash(v1)
            assert rows(signal(new_version))==rows(new_run)
        finally: shutdown(worker)
