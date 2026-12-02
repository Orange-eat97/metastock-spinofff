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


@pytest.fixture(scope="module")
def v03_db(db):
    with psycopg.connect(ADMIN,autocommit=True) as admin:
        admin.execute((Path(__file__).parent/'v03_fixture.sql').read_text())
    return db


def test_v03_explorer_revision_replay_and_sql_numpy_parity(v03_db):
    """Real runtime role, exact revision lineage, actual SQL quantile reductions.

    Both revisions are prepublished in the producer-shaped fixture. Live S1
    publication/worker outage remains a separate integration-lead gate.
    """
    from evaluation.domain.forward import aggregate
    from psycopg.rows import dict_row
    db=v03_db
    old_sig='10000000-0000-0000-0000-000000000002'
    new_sig='10000000-0000-0000-0000-000000000003'
    payload=dict(signal_run_id=old_sig,metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-06',horizons=[1,2,5],baseline=False)
    with TestClient(create_app()) as client:
        _,a=submit(client,'screening-evaluations',dict(screening_run_id='20000000-0000-0000-0000-000000000002',metric_set_version='metrics-1'))
        _,old=submit(client,'forward-evaluations',payload)
        _,new=submit(client,'forward-evaluations',payload|{'signal_run_id':new_sig})
        _,replay=submit(client,'forward-evaluations',payload)
        assert all(r['status']=='succeeded' for r in (a,old,new,replay)),(a,old,new,replay)
        assert {'RETROSPECTIVE_DATA','UNVERIFIED_PRICE_BASIS'}<=set(a['warnings'])
        body=dict(request_id=str(uuid4()),idempotency_key=str(uuid4()),payload=dict(evaluation_run_ids=[old['run_id'],new['run_id']],policy={}))
        assert client.post('/v1/comparisons',json=body).status_code==409
        _,comparison=submit(client,'comparisons',body['payload']|{'policy':{'changed_dimension':'market_revision'}})
        assert comparison['status']=='succeeded',comparison
        with psycopg.connect(db,autocommit=True,row_factory=dict_row) as c:
            def run(r):
                return c.execute('SELECT market_revision,config FROM evaluation_read.runs_v1 WHERE evaluation_run_id=%s',(r['run_id'],)).fetchone()
            def evidence(r):
                return c.execute('SELECT instrument_id,signal_session,horizon_sessions,entry_session,endpoint_session,entry_price,endpoint_price,return_fraction,mfe_fraction,mae_fraction,status,reason FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s ORDER BY instrument_id,signal_session,horizon_sessions',(r['run_id'],)).fetchall()
            def metrics(r):
                return c.execute("SELECT metric_name,horizon_sessions,value,unit,sample_count,status,reason FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s AND scope_key='universe' ORDER BY horizon_sessions,metric_name",(r['run_id'],)).fetchall()
            assert run(old)['market_revision']==run(replay)['market_revision']==1
            assert run(new)['market_revision']==2
            assert run(old)['config']['signal']['semantics_version']=='explorer-2'
            assert run(old)['config']['dataset']['manifest_hash']=='fixture-1'
            assert run(new)['config']['dataset']['manifest_hash']=='fixture-2'
            assert evidence(old)==evidence(replay) and metrics(old)==metrics(replay)
            assert next(m for m in metrics(old) if m['metric_name']=='mean' and m['horizon_sessions']==1)['value']==pytest.approx(.1)
            assert next(m for m in metrics(new) if m['metric_name']=='mean' and m['horizon_sessions']==1)['value']==pytest.approx(.4)
            for r in (old,new,replay):
                # Same persisted events, not a mocked SQL reducer; compare all
                # canonical horizons, values, counts and undefined reasons.
                actual={(m['metric_name'],m['horizon_sessions']):m for m in metrics(r)}
                for m in aggregate(evidence(r),payload['horizons']):
                    row=actual[m['metric_name'],m['horizon_sessions']]
                    assert row['value']==(None if m['value'] is None else pytest.approx(m['value'],abs=1e-12))
                    for k in ('unit','sample_count','status','reason'): assert row[k]==m[k],(r,m,row)
            assert c.execute('SELECT current_user AS name').fetchone()['name']=='evaluation_runtime'
            assert c.execute('SELECT count(*) AS n FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s AND status=\'right_censored\' AND return_fraction IS NULL',(old['run_id'],)).fetchone()['n']>0


def test_v03_sql_numpy_multisymbol_quantiles(db):
    """Compare real staged SQL reductions to the same NumPy event population."""
    from datetime import date
    from evaluation.domain.forward import events,aggregate
    d=[date(2024,7,i) for i in (1,2,3,5,8)]
    cov=dict(price_basis='raw_verified',calendar_status='verified',action_coverage='verified',action_coverage_start=d[0],action_coverage_end=d[3])
    def bar(o,h,l,c): return dict(open=o,high=h,low=l,close=c,volume=100,price_basis='raw_verified')
    a,_=events(1,d,{d[0]:True,d[1]:True,d[2]:False},{d[1]:bar(10,12,9,11),d[2]:bar(10,13,9,12),d[3]:bar(10,12,8,11)},cov,[],[1,2,5],d[0],d[2],d[3])
    b,_=events(2,d,{d[0]:True,d[1]:None,d[2]:True},{d[1]:bar(10,11,9,10),d[2]:bar(10,11,7,8),d[3]:bar(10,12,8,10)},cov,[],[1,2,5],d[0],d[2],d[3])
    rows=a+b
    repo=PostgresRepository(); reader=SqlReader(repo)
    payload=dict(signal_run_id=SIG,metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-06',horizons=[1,2,5],baseline=False)
    # Test-only private staged evidence: no published evaluation is created.
    cfg=reader.admit('forward-evaluations',payload)
    submitted=repo.submit('forward-evaluations','parity-'+str(uuid4()),uuid4(),payload,cfg)
    with repo.worker_lease() as lease:
        job=repo.claim(lease,uuid4()); assert job['run_id']==submitted['run_id']
        repo.stage(job['run_id'],[],rows)
        try:
            actual={(r['metric_name'],r['horizon_sessions']):r for r in repo.forward_summary(job['run_id'],[1,2,5])}
            for expected in aggregate(rows,[1,2,5]):
                r=actual[expected['metric_name'],expected['horizon_sessions']]
                assert r['value']==(None if expected['value'] is None else pytest.approx(expected['value'],abs=1e-12))
                for k in ('sample_count','status','reason','unit'): assert r[k]==expected[k]
            assert actual['mean',2]['value']==pytest.approx(1/30)
            assert actual['p10',2]['value']==pytest.approx(-.14)
            assert actual['p90',2]['value']==pytest.approx(.18)
            assert actual['mean',5]['reason']=='zero_denominator'
            with psycopg.connect(db) as c:
                assert c.execute('SELECT count(*) FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s',(job['run_id'],)).fetchone()[0]==0
        finally:
            repo.fail(lease,job,dict(code='TEST_ONLY',message='Synthetic parity fixture is not publishable',details={}))


def test_v03_producer_eligibility_and_screening_denominators(v03_db):
    from psycopg.rows import dict_row
    sig='10000000-0000-0000-0000-000000000004'
    scr='20000000-0000-0000-0000-000000000004'
    payload=dict(signal_run_id=sig,metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-02',horizons=[1],baseline=False)
    with TestClient(create_app()) as client:
        _,a=submit(client,'screening-evaluations',dict(screening_run_id=scr,metric_set_version='metrics-1'))
        _,c=submit(client,'forward-evaluations',payload)
        assert a['status']==c['status']=='succeeded',(a,c)
        assert {'RETROSPECTIVE_DATA','UNVERIFIED_PRICE_BASIS'}<=set(a['warnings'])
        with psycopg.connect(v03_db,row_factory=dict_row) as conn:
            def metric_row(r,name,h=0):
                return conn.execute("SELECT value,sample_count,status,reason FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s AND metric_name=%s AND scope_key='universe' AND horizon_sessions=%s",(r['run_id'],name,h)).fetchone()
            for name,value,n in [('requested_count',9,9),('passed_count',7,9),('rejected_count',1,9),('unavailable_count',1,9),('coverage',8/9,9),('match_rate',7/8,8),('universe_match_rate',7/9,9)]:
                m=metric_row(a,name); assert m['value']==pytest.approx(value) and m['sample_count']==n
            reasons={4:'corporate_action',5:'unknown_action_coverage',6:'unsupported_price_basis',7:'missing_or_invalid_bar',8:'zero_volume_entry',9:'unknown_calendar'}
            rows=conn.execute('SELECT instrument_id,status,reason,return_fraction,mfe_fraction,mae_fraction FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s ORDER BY instrument_id',(c['run_id'],)).fetchall()
            assert [r['instrument_id'] for r in rows]==[1,4,5,6,7,8,9]
            assert rows[0]['status']=='valid' and rows[0]['return_fraction']==pytest.approx(.1)
            for r in rows[1:]:
                assert r['status']=='unavailable' and r['reason']==reasons[r['instrument_id']]
                assert all(r[k] is None for k in ('return_fraction','mfe_fraction','mae_fraction'))
            for name,value,n in [('event_count',7,7),('valid_count',1,7),('unavailable_count',6,7),('coverage',1/7,7),('mean',.1,1)]:
                m=metric_row(c,name,1); assert m['value']==pytest.approx(value) and m['sample_count']==n
            assert metric_row(c,'unknown_signal_count')['value']==1


@pytest.fixture(scope='module')
def v04_db(v03_db):
    with psycopg.connect(ADMIN,autocommit=True) as admin:
        admin.execute((Path(__file__).parent/'v04_fixture.sql').read_text())
    return v03_db


V04_SIG='10000000-0000-0000-0000-000000000005'
V04_PAYLOAD=dict(signal_run_id=V04_SIG,metric_set_version='metrics-1',start_date='2025-01-02',end_date='2025-01-06',horizons=[1,2],baseline=False)


def test_v04_relaxed_price_series_published_events_and_old_replay(v04_db):
    from evaluation.adapters.postgres import hash_json
    with TestClient(create_app()) as client:
        cap=client.get('/v1/capabilities').json(); assert set(cap['research_modes'])=={'strict','price_series'}
        body,strict=submit(client,'forward-evaluations',V04_PAYLOAD)
        assert strict['status']=='succeeded',strict
        same=client.post('/v1/forward-evaluations',json=body|{'payload':V04_PAYLOAD|{'research_mode':'strict'}})
        assert same.status_code==200 and same.json()['run_id']==strict['run_id']
        conflict=client.post('/v1/forward-evaluations',json=body|{'payload':V04_PAYLOAD|{'research_mode':'price_series'}})
        assert conflict.status_code==409 and conflict.json()['code']=='IDEMPOTENCY_CONFLICT'
        relaxed_payload=V04_PAYLOAD|{'research_mode':'price_series'}
        relaxed_body,relaxed=submit(client,'forward-evaluations',relaxed_payload)
        assert relaxed['status']=='succeeded',relaxed
        rid=relaxed['run_id']
        assert {'PRICE_SERIES_HYPOTHETICAL','CORPORATE_ACTION_ACCOUNTING_NOT_MODELED','UNKNOWN_ACTION_COVERAGE','REPORTED_CORPORATE_ACTIONS','RETROSPECTIVE'}<=set(relaxed['warnings'])
        assert relaxed['summary']['research_mode']=='price_series'
        with psycopg.connect(v04_db,autocommit=True,row_factory=psycopg.rows.dict_row) as conn:
            job=conn.execute('SELECT canonical_payload,request_hash FROM evaluation_private.jobs WHERE run_id=%s',(strict['run_id'],)).fetchone()
            assert job['canonical_payload']==V04_PAYLOAD and job['request_hash']==hash_json(V04_PAYLOAD)
            run=conn.execute('SELECT config,market_revision,metric_set_version FROM evaluation_read.runs_v1 WHERE evaluation_run_id=%s',(rid,)).fetchone()
            assert run['config']['request']==relaxed_payload and run['config']['market_inputs']['10']['source']=='fixture'
            assert run['config']['research_mode']=='price_series' and run['market_revision']==1 and run['metric_set_version']=='metrics-1'
            def evidence(r): return conn.execute('SELECT instrument_id,signal_session,horizon_sessions,entry_price,endpoint_price,return_fraction,mfe_fraction,mae_fraction,status,reason FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s ORDER BY instrument_id,signal_session,horizon_sessions',(r,)).fetchall()
            prior=evidence(rid); assert len(prior)==20
            first={(x['instrument_id'],x['horizon_sessions']):x for x in prior if x['signal_session'].isoformat()=='2025-01-02'}
            assert first[(10,1)]['return_fraction']==pytest.approx(12/11-1)
            assert first[(10,2)]['return_fraction']==pytest.approx(13/11-1)
            assert first[(10,2)]['mae_fraction']==pytest.approx(10/11-1)
            assert tuple(first[(11,2)][k] for k in ('return_fraction','mfe_fraction','mae_fraction'))==pytest.approx((-.5,.05,-.51))
            assert first[(12,1)]['status']=='valid' and first[(12,2)]['reason']=='missing_or_invalid_bar'
            assert first[(16,1)]['status']=='valid' and first[(16,2)]['reason']=='missing_or_invalid_bar'
            for i,reason in [(13,'zero_volume_entry'),(14,'missing_or_invalid_bar'),(15,'unsupported_price_basis'),(17,'missing_or_invalid_bar'),(18,'unknown_calendar')]:
                assert first[(i,1)]['reason']==reason and first[(i,1)]['return_fraction'] is None
            assert sum(x['status']=='right_censored' for x in prior)==2
            strict_evidence=evidence(strict['run_id']); assert not any(x['status']=='valid' for x in strict_evidence)
            from evaluation.domain.forward import aggregate
            oracle=aggregate(prior,[1,2])
            published=conn.execute("SELECT metric_name,horizon_sessions,value,status,reason,sample_count,provenance FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s AND scope_key='universe'",(rid,)).fetchall()
            actual={(m['metric_name'],m['horizon_sessions']):m for m in published}
            for m in oracle:
                a=actual[(m['metric_name'],m['horizon_sessions'])]
                assert a['value']==(None if m['value'] is None else pytest.approx(m['value'],abs=1e-12))
                assert (a['status'],a['reason'],a['sample_count'])==(m['status'],m['reason'],m['sample_count'])
                assert a['provenance']['research_mode']=='price_series' and a['provenance']['market_revision']==1
            assert actual[('valid_count',1)]['value']==4 and actual[('valid_count',2)]['value']==2
            assert actual[('unknown_signal_count',0)]['value']==1
            assert actual[('mean_instrument_return',2)]['sample_count']==2
        # Explicit different-revision correction fixture; prior pinned rows remain immutable.
        _,new=submit(client,'forward-evaluations',relaxed_payload|{'signal_run_id':'10000000-0000-0000-0000-000000000006'})
        assert new['status']=='succeeded',new
        replay=client.post('/v1/forward-evaluations',json=relaxed_body)
        assert replay.status_code==200 and replay.json()['run_id']==rid
        _,again=submit(client,'forward-evaluations',relaxed_payload); assert again['status']=='succeeded',again
        with psycopg.connect(v04_db,autocommit=True,row_factory=psycopg.rows.dict_row) as conn:
            assert evidence(rid)==prior and evidence(again['run_id'])==prior
            corrected=evidence(new['run_id']); assert corrected[0]['return_fraction']==pytest.approx(1)
        for policy in ({},{'changed_dimension':'price_basis'},{'changed_dimension':'execution_config'}):
            bad=client.post('/v1/comparisons',json=dict(request_id=str(uuid4()),idempotency_key=str(uuid4()),payload=dict(evaluation_run_ids=[strict['run_id'],rid],policy=policy)))
            assert bad.status_code==409 and bad.json()['code']=='INCOMPATIBLE_COMPARISON'
        _,good=submit(client,'comparisons',dict(evaluation_run_ids=[rid,again['run_id']],policy={}))
        assert good['status']=='succeeded' and good['summary']['research_mode']=='price_series'


def test_v04_pack_b_manifest_mode_and_pack_a_diagnostics(v04_db):
    with TestClient(create_app()) as client:
        _,b=submit(client,'backtest-evaluations',dict(backtest_run_id='30000000-0000-0000-0000-000000000002',metric_set_version='metrics-1'))
        _,strict=submit(client,'backtest-evaluations',dict(backtest_run_id='30000000-0000-0000-0000-000000000003',metric_set_version='metrics-1'))
        assert b['status']==strict['status']=='succeeded',(b,strict)
        assert b['summary']['research_mode']=='price_series' and {'PRICE_SERIES_HYPOTHETICAL','CORPORATE_ACTION_ACCOUNTING_NOT_MODELED'}<=set(b['warnings'])
        _,on=submit(client,'screening-evaluations',dict(screening_run_id='20000000-0000-0000-0000-000000000005',metric_set_version='metrics-1'))
        _,off=submit(client,'screening-evaluations',dict(screening_run_id='20000000-0000-0000-0000-000000000006',metric_set_version='metrics-1'))
        assert on['status']==off['status']=='succeeded'
        assert on['summary']['diagnostics_available'] is True and off['summary']['diagnostics_available'] is False
        with psycopg.connect(v04_db,autocommit=True,row_factory=psycopg.rows.dict_row) as conn:
            def m(run,name,scope='universe'):
                return conn.execute('SELECT value,status,reason,sample_count,provenance FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s AND metric_name=%s AND scope_key=%s',(run,name,scope)).fetchone()
            assert m(b['run_id'],'total_return','instrument:10')['value']==pytest.approx(.02)
            assert m(b['run_id'],'total_return','instrument:11')['value']==pytest.approx(-.05)
            assert m(b['run_id'],'valid_count')['value']==2 and m(b['run_id'],'unavailable_count')['value']==7
            assert m(b['run_id'],'total_return','instrument:12')['value'] is None
            p=m(b['run_id'],'total_return','instrument:10')['provenance']; assert p['research_mode']=='price_series' and p['execution_semantics']=='hypothetical-price-series-1' and p['source']=='fixture'
            assert m(on['run_id'],'condition.entry.pass_rate')['value']==1
            assert m(off['run_id'],'condition_diagnostics')['status']=='not_available' and m(off['run_id'],'condition_diagnostics')['reason']=='missing_input'
            assert m(on['run_id'],'match_rate')['value']==m(off['run_id'],'match_rate')['value']==1
            assert conn.execute('SELECT count(*) AS n FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s',(off['run_id'],)).fetchone()['n']==9
        bad=client.post('/v1/comparisons',json=dict(request_id=str(uuid4()),idempotency_key=str(uuid4()),payload=dict(evaluation_run_ids=[b['run_id'],strict['run_id']],policy={'changed_dimension':'execution_config'})))
        assert bad.status_code==409
