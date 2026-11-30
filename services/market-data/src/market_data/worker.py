import logging,os
from uuid import uuid4
from .domain import Fault
from .providers import csv_rows,fixture_rows
from .staging import stage
from .planned_ingest import execute_plan
from .repository import db,persist_stage,publish
from psycopg.types.json import Jsonb
log=logging.getLogger(__name__)

def ingest(job):
    p=job['canonical_payload']; op=job['operation']
    if op=='ingestions' and '_plan' in p:
        bars,scopes,report=execute_plan(p['_plan'])
        if p['mode']=='refresh' and report['missing']:
            report['reasons']['PROVIDER_PARTIAL']=report['missing']
            report['rejected']+=report['missing']
        with db() as c: persist_stage(c,job['run_id'],p['provider'],bars,scopes,report)
        return
    if op=='imports':
        source=p['source']; basis=p['price_basis']; ex=p['exchange']; requested=None
        rows=csv_rows(os.environ.get('MARKET_IMPORT_ROOT','/imports'),p)
    else:
        source=p['provider']; basis='raw_verified' if source=='fixture' else 'vendor_reported_unverified'; ex='XNYS'
        tickers=p['tickers']; start=p['start_date']; end=p['end_date']; requested=(tickers,start,end)
        if source=='fixture': rows=fixture_rows(tickers,start,end)
        else: raise Fault('REPLAN_REQUIRED','Legacy Yahoo job needs a new planned attempt',409)
    bars,scopes,report=stage(rows,ex,source,basis,requested)
    if not bars and not report['rejected']: raise Fault('NO_DATA','Provider or file returned no data',409)
    with db() as c: persist_stage(c,job['run_id'],source,bars,scopes,report)

def worker(stop):
    token=uuid4()
    while not stop.is_set():
        try:
            with db() as lock:
                if not lock.execute('SELECT pg_try_advisory_lock(81263001) AS locked').fetchone()['locked']:
                    stop.wait(1); continue
                lock.execute("UPDATE jobs SET status='failed',finished_at=now(),error=%s WHERE status='running'",(Jsonb({'code':'WORKER_LOST','message':'Previous worker stopped','details':{}}),)); lock.commit()
                while not stop.is_set():
                    with db() as c:
                        job=c.execute("SELECT * FROM jobs WHERE status='pending' ORDER BY submitted_at,run_id LIMIT 1 FOR UPDATE SKIP LOCKED").fetchone()
                        if job: c.execute("UPDATE jobs SET status='running',started_at=now(),heartbeat_at=now(),worker_token=%s WHERE run_id=%s",(token,job['run_id']))
                    if not job: stop.wait(.5); continue
                    try:
                        if job['operation']=='publications':
                            with db() as c: publish(c,job['run_id'],job['canonical_payload'])
                        else: ingest(job)
                    except Exception as e:
                        error=e.error if isinstance(e,Fault) else {'code':'INTERNAL_ERROR','message':'Job failed','details':{}}
                        log.warning('job_failed run_id=%s code=%s',job['run_id'],error['code'])
                        with db() as c: c.execute("UPDATE jobs SET status='failed',finished_at=now(),error=%s WHERE run_id=%s AND status='running'",(Jsonb(error),job['run_id']))
        except Exception:
            log.warning('worker_connection_unavailable'); stop.wait(2)
