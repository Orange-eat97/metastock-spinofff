"""Run against a fresh, disposable signal_test database with roles and fixture preloaded."""
import os
import threading
import time
from uuid import uuid4
import psycopg
import pytest
from signal_service.adapters.postgres import Postgres
from signal_service.adapters.talib_indicators import TalibBackend
from signal_service.domain.errors import ServiceError

DSN=os.getenv("SIGNAL_TEST_RUNTIME_DSN")
CONSUMER=os.getenv("SIGNAL_TEST_CONSUMER_DSN")
pytestmark=pytest.mark.skipif(not DSN or not CONSUMER,reason="requires disposable PostgreSQL with real runtime and consumer roles")

def test_durable_workflow():
    with psycopg.connect(DSN,autocommit=True) as conn:
        assert conn.execute("SELECT current_user,current_database()").fetchone()==("signal_runtime","signal_test")
        repo=Postgres(conn)
        stop=threading.Event()
        def work():
            with psycopg.connect(DSN,autocommit=True) as worker_conn:
                Postgres(worker_conn,TalibBackend()).work(stop)
        thread=threading.Thread(target=work,daemon=True)
        def submit(op,p,key=None):
            return repo.submit(op,uuid4(),key or str(uuid4()),p)[0]
        def poll(run):
            for _ in range(200):
                result=repo.get(run)
                if result["status"] in ("succeeded","failed"):
                    assert result["status"]=="succeeded",result
                    return result["result_ids"]
                time.sleep(.05)
            pytest.fail("job timed out")
        p=dict(strategy_id=None,name="test",semantics_version="explorer-1",entry={"call":"gt","args":[{"field":"close"},{"literal":10}]},exit=None,outputs={"close":{"field":"close"}})
        key=str(uuid4())
        r=submit("strategies",p,key)
        assert r["status"]=="pending"
        assert submit("strategies",p,key)["run_id"]==r["run_id"]
        with pytest.raises(ServiceError) as err: submit("strategies",{**p,"name":"different"},key)
        assert err.value.status==409
        thread.start()
        try:
            ids=poll(r["run_id"])
            q=dict(strategy_version_id=ids["strategy_version_id"],market_revision=1,instrument_ids=[1,2,3],start_date="2025-01-03",end_date="2025-01-03",diagnostics=True)
            old=poll(submit("signals",q)["run_id"])["signal_run_id"]
            new=poll(submit("signals",{**q,"market_revision":2})["run_id"])["signal_run_id"]
            replay=poll(submit("signals",q)["run_id"])["signal_run_id"]
            def values(run):
                return conn.execute("SELECT instrument_id,entry_signal FROM signal_read.signals_v1 WHERE signal_run_id=%s ORDER BY instrument_id",(run,)).fetchall()
            assert values(old)==values(replay)==[(1,True),(2,False),(3,None)]
            assert values(new)==[(1,False),(2,False),(3,None)]
            s=poll(submit("screenings",dict(signal_run_id=old,as_of="2025-01-03",sort_output="close",descending=True))["run_id"])
            # signal_runtime can resolve its private table and confirm that the
            # consumer has no write grant without granting the consumer schema
            # metadata access merely to perform the probe.
            assert not conn.execute("SELECT has_table_privilege('evaluation_runtime','signal_private.signal_rows','DELETE')").fetchone()[0]
            with psycopg.connect(CONSUMER,autocommit=True) as consumer:
                assert consumer.execute("SELECT current_user").fetchone()[0]=="evaluation_runtime"
                assert consumer.execute("SELECT status FROM signal_read.screening_results_v1 WHERE screening_run_id=%s ORDER BY sort_rank",(s["screening_run_id"],)).fetchall()==[("passed",),("rejected",),("unavailable",)]
                assert not consumer.execute("SELECT has_table_privilege(current_user,'signal_read.signals_v1','DELETE')").fetchone()[0]
                for sql in ("SELECT run_id FROM signal_private.jobs","DELETE FROM signal_private.signal_rows","CREATE TABLE signal_read.probe(x int)"):
                    with pytest.raises(psycopg.errors.InsufficientPrivilege): consumer.execute(sql)
                # PostgreSQL checks whether a multi-table view is updatable before
                # reporting the missing DELETE grant. Both outcomes deny the write;
                # the privilege probes above establish that no DELETE right exists.
                with pytest.raises((psycopg.errors.InsufficientPrivilege,psycopg.errors.ObjectNotInPrerequisiteState)):
                    consumer.execute("DELETE FROM signal_read.signals_v1")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("DELETE FROM market_read.daily_ohlcv_v1")
            assert conn.execute("SELECT count(*) FROM signal_read.condition_results_v1 WHERE signal_run_id=%s",(old,)).fetchone()[0]==3
        finally:
            stop.set()
            thread.join(10)
