"""Opt-in actual PostgreSQL 17 contract fixture. Use a disposable cluster only.
No upstream HTTP processes are needed; fixture producer views implement the read subset.
"""
import os,time
from pathlib import Path
from uuid import uuid4
import pytest

psycopg=pytest.importorskip('psycopg')
from psycopg import sql
from psycopg.conninfo import make_conninfo
from fastapi.testclient import TestClient
from evaluation.api.routes import create_app
from evaluation.adapters.postgres import PostgresRepository
from evaluation.adapters.read_sql import SqlReader
from evaluation.domain.metrics import metric

ADMIN=os.getenv('EVALUATION_TEST_ADMIN_DSN')
pytestmark=pytest.mark.skipif(not ADMIN,reason='Set EVALUATION_TEST_ADMIN_DSN to a disposable PostgreSQL cluster')

# Stable IDs are fixture-only; real producer IDs are resolved by the coordinator.
SIG='10000000-0000-0000-0000-000000000001'
SCR='20000000-0000-0000-0000-000000000001'
BT='30000000-0000-0000-0000-000000000001'

@pytest.fixture(scope='module')
def db():
    password=str(uuid4()); created=[]
    with psycopg.connect(ADMIN,autocommit=True) as admin:
        names=('evaluation_owner','evaluation_runtime','coordinator_runtime')
        # Refuse to run against an existing app cluster or role names.
        assert not admin.execute('SELECT 1 FROM pg_roles WHERE rolname=ANY(%s)',(list(names),)).fetchone(), 'Disposable cluster required'
        assert not admin.execute("SELECT 1 FROM pg_namespace WHERE nspname IN ('market_read','signal_read','backtest_read','evaluation_private','evaluation_read','market_private')").fetchone(), 'Disposable database required'
        try:
            for name in names:
                admin.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER PASSWORD {}').format(sql.Identifier(name),sql.Literal(password))); created.append(name)
            dbname=admin.execute('SELECT current_database()').fetchone()[0]
            admin.execute(sql.SQL('GRANT CREATE ON DATABASE {} TO evaluation_owner').format(sql.Identifier(dbname)))
            admin.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            admin.execute((Path(__file__).parent/'upstream_fixture.sql').read_text())
            admin.execute('SET ROLE evaluation_owner')
            try: admin.execute((Path(__file__).parents[2]/'migrations/001_evaluation.sql').read_text())
            finally: admin.execute('RESET ROLE')
            old=os.environ.get('EVALUATION_DATABASE_URL'); os.environ['EVALUATION_DATABASE_URL']=make_conninfo(ADMIN,user='evaluation_runtime',password=password)
            try: yield os.environ['EVALUATION_DATABASE_URL']
            finally:
                if old is None: os.environ.pop('EVALUATION_DATABASE_URL',None)
                else: os.environ['EVALUATION_DATABASE_URL']=old
        finally:
            for schema in ('evaluation_read','evaluation_private','backtest_read','signal_read','market_read','market_private'):
                admin.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))
            for name in reversed(created):
                admin.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(name)))
                admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(name)))


def submit(client,op,payload,key=None):
    body=dict(request_id=str(uuid4()),idempotency_key=key or str(uuid4()),payload=payload)
    res=client.post('/v1/'+op,json=body); assert res.status_code in (200,202),res.text
    rid=res.json()['run_id']; deadline=time.monotonic()+20
    while time.monotonic()<deadline:
        state=client.get('/v1/runs/'+rid).json()
        if state['status'] in ('succeeded','failed'): return body,state
        time.sleep(.05)
    pytest.fail('job timed out')


def test_end_to_end_and_replay(db):
    with TestClient(create_app()) as client:
        assert client.get('/health/ready').status_code==200
        _,a=submit(client,'screening-evaluations',dict(screening_run_id=SCR,metric_set_version='metrics-1'))
        _,b=submit(client,'backtest-evaluations',dict(backtest_run_id=BT,metric_set_version='metrics-1'))
        payload=dict(signal_run_id=SIG,metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-06',horizons=[1,2],baseline=False)
        body,c=submit(client,'forward-evaluations',payload)
        assert [x['status'] for x in (a,b,c)]==['succeeded']*3,(a,b,c)
        replay=client.post('/v1/forward-evaluations',json=body); assert replay.status_code==200 and replay.json()['run_id']==c['run_id']
        assert client.get('/v1/runs/by-key',params=dict(operation='forward-evaluations',idempotency_key=body['idempotency_key'])).json()['run_id']==c['run_id']
        assert client.post('/v1/forward-evaluations',json=body|{'payload':payload|{'horizons':[2]}}).status_code==409
        _,again=submit(client,'forward-evaluations',payload)
        _,comparison=submit(client,'comparisons',dict(evaluation_run_ids=[c['run_id'],again['run_id']],policy={}))
        assert comparison['status']=='succeeded',comparison
        assert client.post('/v1/comparisons',json=dict(request_id=str(uuid4()),idempotency_key='bad-pack',payload=dict(evaluation_run_ids=[a['run_id'],c['run_id']],policy={}))).status_code==409
        with psycopg.connect(db,autocommit=True) as conn:
            def value(rid,name,h=0,scope='universe'):
                return conn.execute('SELECT value FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s AND metric_name=%s AND horizon_sessions=%s AND scope_key=%s',(rid,name,h,scope)).fetchone()[0]
            assert value(a['run_id'],'coverage')==pytest.approx(2/3)
            assert value(b['run_id'],'total_return',scope='instrument:1')==pytest.approx(.02)
            assert value(c['run_id'],'mean',1)==pytest.approx(.1)
            assert value(c['run_id'],'mean',2)==pytest.approx(.2)
            assert value(c['run_id'],'right_censored_count',1)==1
            assert value(c['run_id'],'mean',1)==value(again['run_id'],'mean',1)
            assert conn.execute('SELECT market_revision FROM evaluation_read.runs_v1 WHERE evaluation_run_id=%s',(c['run_id'],)).fetchone()[0]==1
            assert conn.execute('SELECT current_user').fetchone()[0]=='evaluation_runtime'
            for query in ('SELECT * FROM market_private.secret','DELETE FROM market_read.daily_ohlcv_v1','INSERT INTO market_read.daily_ohlcv_v1 DEFAULT VALUES','UPDATE market_read.daily_ohlcv_v1 SET volume=0','CREATE TABLE evaluation_read.illegal(id int)'):
                with pytest.raises(psycopg.errors.InsufficientPrivilege): conn.execute(query)


def test_private_staging_and_orphan_recovery(db):
    repo=PostgresRepository(); reader=SqlReader(repo)
    payload=dict(screening_run_id=SCR,metric_set_version='metrics-1'); cfg=reader.admit('screening-evaluations',payload)
    row=repo.submit('screening-evaluations','orphan-'+str(uuid4()),uuid4(),payload,cfg)
    with repo.worker_lease() as lease:
        job=repo.claim(lease,uuid4()); assert job['run_id']==row['run_id']
        repo.stage(job['run_id'],[metric('fake',1)])
        with psycopg.connect(db) as conn:
            assert conn.execute('SELECT count(*) FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s',(job['run_id'],)).fetchone()[0]==0
    with repo.worker_lease() as lease:
        assert lease is not None
        lost=repo.get(row['run_id']); assert lost['status']=='failed' and lost['error']['code']=='WORKER_LOST'
