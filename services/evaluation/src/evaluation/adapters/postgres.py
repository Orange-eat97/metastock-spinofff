"""Owner-local durable jobs, private staging and atomic publication."""
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID, uuid4
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .. import __version__
from ..domain.errors import ServiceError
from ..domain.metrics import metric, ratio

POOL_LIMIT=4
_slots=BoundedSemaphore(POOL_LIMIT)
LOCK_KEY=913_400_004


def json_default(x):
    if isinstance(x,(UUID,date,datetime)): return str(x)
    if isinstance(x,Decimal): return str(x)
    raise TypeError(type(x).__name__)


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False,default=json_default)


def normalize(value): return json.loads(canonical(value))
def hash_json(value): return sha256(canonical(value).encode()).hexdigest()
def jb(value): return Jsonb(normalize(value))


def version():
    path=Path(os.environ.get('EVALUATION_LOCKFILE',Path(__file__).resolve().parents[3]/'requirements.lock'))
    return {'implementation_version':__version__,'build_id':os.environ.get('EVALUATION_BUILD_ID','local-unversioned'),'dependency_lock_digest':sha256(path.read_bytes()).hexdigest() if path.is_file() else 'unavailable'}


@contextmanager
def connect():
    if not _slots.acquire(timeout=5): raise ServiceError('DATABASE_BUSY','Database connection limit reached',503)
    try:
        dsn=os.environ.get('EVALUATION_DATABASE_URL')
        if not dsn: raise ServiceError('DATABASE_UNAVAILABLE','Evaluation database is not configured',503)
        with psycopg.connect(dsn,connect_timeout=5,row_factory=dict_row,autocommit=True,options='-c statement_timeout=120000 -c lock_timeout=10000') as conn:
            yield conn
    finally: _slots.release()


METRIC_COLS=('scope_key','instrument_id','metric_name','horizon_sessions','value','unit','sample_count','status','reason','provenance')
EVENT_COLS=('instrument_id','signal_session','horizon_sessions','entry_session','endpoint_session','entry_price','endpoint_price','return_fraction','mfe_fraction','mae_fraction','status','reason')


class PostgresRepository:
    def __init__(self, connection=connect): self.connection=connection

    def ready(self):
        with self.connection() as c:
            row=c.execute("SELECT current_user AS role, rolsuper, to_regclass('evaluation_private.jobs') AS jobs,to_regclass('evaluation_read.runs_v1') AS runs FROM pg_roles WHERE rolname=current_user").fetchone()
            return bool(row and not row['rolsuper'] and row['role']=='evaluation_runtime' and row['jobs'] and row['runs'])

    def by_key(self,op,key):
        with self.connection() as c:
            return c.execute('SELECT run_id,operation,request_hash,status,result_ids,warnings,error,summary,submitted_at,started_at,finished_at FROM evaluation_private.jobs WHERE operation=%s AND idempotency_key=%s',(op,key)).fetchone()

    def get(self,rid):
        with self.connection() as c:
            return c.execute('SELECT run_id,operation,request_hash,status,result_ids,warnings,error,summary,submitted_at,started_at,finished_at FROM evaluation_private.jobs WHERE run_id=%s',(rid,)).fetchone()

    def submit(self,op,key,request_id,payload,admitted):
        digest=hash_json(payload); rid=uuid4()
        with self.connection() as c, c.transaction():
            c.execute('''INSERT INTO evaluation_private.jobs(run_id,operation,idempotency_key,request_id,canonical_payload,request_hash,admitted_config,status)
             VALUES(%s,%s,%s,%s,%s,%s,%s,'pending') ON CONFLICT(operation,idempotency_key) DO NOTHING''',(rid,op,key,request_id,jb(payload),digest,jb(admitted)))
            row=c.execute('SELECT run_id,operation,request_hash,status,result_ids,warnings,error,summary,submitted_at,started_at,finished_at FROM evaluation_private.jobs WHERE operation=%s AND idempotency_key=%s',(op,key)).fetchone()
            if row['request_hash']!=digest: raise ServiceError('IDEMPOTENCY_CONFLICT','Idempotency key reused with a different payload',409)
            return row

    @contextmanager
    def worker_lease(self):
        with self.connection() as c:
            if not c.execute('SELECT pg_try_advisory_lock(%s) AS acquired',(LOCK_KEY,)).fetchone()['acquired']:
                yield None; return
            try:
                c.execute("""UPDATE evaluation_private.jobs SET status='failed',finished_at=now(),error=%s WHERE status='running'""",(jb(dict(code='WORKER_LOST',message='Previous worker ownership was lost',details={})),))
                yield c
            finally:
                c.execute('SELECT pg_advisory_unlock(%s)',(LOCK_KEY,))

    def claim(self,c,token):
        with c.transaction():
            return c.execute('''WITH next AS (SELECT run_id FROM evaluation_private.jobs WHERE status='pending' ORDER BY submitted_at,run_id FOR UPDATE SKIP LOCKED LIMIT 1)
              UPDATE evaluation_private.jobs j SET status='running',started_at=now(),heartbeat_at=now(),worker_token=%s FROM next WHERE j.run_id=next.run_id
              RETURNING j.run_id,j.operation,j.canonical_payload,j.admitted_config,j.worker_token''',(token,)).fetchone()

    def heartbeat(self,c,rid,token):
        result=c.execute("UPDATE evaluation_private.jobs SET heartbeat_at=now() WHERE run_id=%s AND worker_token=%s AND status='running'",(rid,token))
        if result.rowcount!=1: raise ServiceError('WORKER_LOST','Job ownership was lost',503)

    def stage(self,rid,metrics,events=()):
        # Fixed SQL identifiers, parameterised values; short transactions for bounded batches.
        for records,cols,table in ((metrics,METRIC_COLS,'metrics'),(events,EVENT_COLS,'forward_events')):
            for offset in range(0,len(records),2000):
                chunk=records[offset:offset+2000]
                params=[(rid,*(jb(row.get(k,{})) if k=='provenance' else row[k] for k in cols)) for row in chunk]
                with self.connection() as c,c.transaction(),c.cursor() as cur:
                    cur.executemany(f"INSERT INTO evaluation_private.{table}(evaluation_run_id,{','.join(cols)}) VALUES({','.join(['%s']*(len(cols)+1))})",params)

    def forward_summary(self,rid,horizons):
        # Aggregate staged evidence in PostgreSQL; memory does not grow with all events.
        with self.connection() as c:
            rows=c.execute('''SELECT horizon_sessions,count(*) AS event_count,
                count(*) FILTER (WHERE status='valid') AS valid_count,
                count(*) FILTER (WHERE status='unavailable') AS unavailable_count,
                count(*) FILTER (WHERE status='right_censored') AS right_censored_count,
                avg(return_fraction) AS mean,percentile_cont(.5) WITHIN GROUP(ORDER BY return_fraction) AS median,
                stddev_samp(return_fraction) AS sample_std,percentile_cont(.1) WITHIN GROUP(ORDER BY return_fraction) AS p10,
                percentile_cont(.9) WITHIN GROUP(ORDER BY return_fraction) AS p90,
                count(*) FILTER(WHERE return_fraction>0) AS hits,avg(mfe_fraction) AS mean_mfe,avg(mae_fraction) AS mean_mae
                FROM evaluation_private.forward_events WHERE evaluation_run_id=%s GROUP BY horizon_sessions''',(rid,)).fetchall()
        data={r['horizon_sessions']:r for r in rows}; out=[]
        for h in horizons:
            r=data.get(h,{}); n=r.get('valid_count',0); count=r.get('event_count',0)
            for k in ('event_count','valid_count','unavailable_count','right_censored_count'):
                out.append(metric(k,r.get(k,0),'count',count,horizon=h))
            out.append(metric('coverage',ratio(n,count),n=count,reason='zero_denominator',horizon=h))
            for k in ('mean','median','sample_std','p10','p90','mean_mfe','mean_mae'):
                out.append(metric(k,r.get(k),n=n,reason='insufficient_observations' if k=='sample_std' else 'zero_denominator',horizon=h))
            out.append(metric('hit_rate',ratio(r.get('hits',0),n),n=n,reason='zero_denominator',horizon=h))
        return out

    def evaluation_runs(self,ids):
        with self.connection() as c:
            rows=c.execute('SELECT evaluation_run_id,pack,input_run_id,market_revision,metric_set_version,config,summary,warnings FROM evaluation_read.runs_v1 WHERE evaluation_run_id=ANY(%s::uuid[])',(ids,)).fetchall()
        mapped={str(r['evaluation_run_id']):r for r in rows}
        if any(str(i) not in mapped for i in ids): raise ServiceError('MISSING_INPUT','Published evaluation ID not found',404)
        return [mapped[str(i)] for i in ids]

    def publish(self,c,job,summary,warnings,metric_count=0,event_count=0):
        rid=job['run_id']; cfg=job['admitted_config']; payload=job['canonical_payload']; token=job['worker_token']
        with c.transaction():
            self.heartbeat(c,rid,token)
            if job['operation']=='comparisons':
                c.execute('INSERT INTO evaluation_private.comparisons(comparison_id,evaluation_ids,policy,summary) VALUES(%s,%s,%s,%s)',(rid,jb(payload['evaluation_run_ids']),jb(payload['policy']),jb(summary)))
                result={'comparison_id':str(rid)}
            else:
                for table,count in [('metrics',metric_count),('forward_events',event_count)]:
                    actual=c.execute(f'SELECT count(*) AS n FROM evaluation_private.{table} WHERE evaluation_run_id=%s',(rid,)).fetchone()['n']
                    if actual!=count: raise ServiceError('PUBLICATION_MISMATCH','Staged row count mismatch',409)
                input_id=next(payload[k] for k in ('screening_run_id','backtest_run_id','signal_run_id') if k in payload)
                v=version()
                c.execute('''INSERT INTO evaluation_private.runs(evaluation_run_id,pack,input_run_id,market_revision,metric_set_version,config,config_hash,implementation_version,build_id,dependency_lock_digest,warnings,summary)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',(rid,cfg['pack'],input_id,cfg['compatibility']['market_revision'],payload['metric_set_version'],jb(cfg),hash_json(cfg),v['implementation_version'],v['build_id'],v['dependency_lock_digest'],jb(warnings),jb(summary)))
                result={'evaluation_run_id':str(rid)}
            c.execute("UPDATE evaluation_private.jobs SET status='succeeded',finished_at=now(),result_ids=%s,warnings=%s,summary=%s WHERE run_id=%s AND worker_token=%s",(jb(result),jb(warnings),jb(summary),rid,token))

    def fail(self,c,job,error):
        c.execute("UPDATE evaluation_private.jobs SET status='failed',finished_at=now(),error=%s WHERE run_id=%s AND worker_token=%s AND status='running'",(jb(error),job['run_id'],job['worker_token']))
