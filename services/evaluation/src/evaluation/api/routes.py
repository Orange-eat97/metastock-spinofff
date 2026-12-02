from contextlib import asynccontextmanager
import logging
import threading
from typing import Literal
from uuid import UUID
import psycopg
from fastapi import FastAPI,Response,Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from ..adapters.postgres import PostgresRepository,hash_json,version
from ..adapters.read_sql import SqlReader
from ..application.worker import run_worker
from ..domain.errors import ServiceError
from .models import Command,ScreeningPayload,BacktestPayload,ForwardPayload,ComparisonPayload,RunResponse

LOG=logging.getLogger('evaluation.api')
MAX_BODY=65536
OPS=Literal['screening-evaluations','backtest-evaluations','forward-evaluations','comparisons']


class BodyLimit:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method']!='POST': return await self.app(scope,receive,send)
        data=bytearray()
        while True:
            msg=await receive()
            if msg['type']=='http.disconnect': return
            data.extend(msg.get('body',b''))
            if len(data)>MAX_BODY:
                return await JSONResponse({'code':'REQUEST_TOO_LARGE','message':'Maximum request size is 64 KiB','details':{}},status_code=413)(scope,receive,send)
            if not msg.get('more_body'): break
        sent=False
        async def replay():
            nonlocal sent
            if not sent:
                sent=True; return {'type':'http.request','body':bytes(data),'more_body':False}
            return await receive()
        await self.app(scope,replay,send)


def create_app(repo=None,reader=None,*,start_worker=True):
    repo=repo if repo is not None else PostgresRepository(); reader=reader if reader is not None else SqlReader(repo)
    @asynccontextmanager
    async def lifespan(app):
        stop=threading.Event(); worker=None
        if start_worker:
            worker=threading.Thread(target=run_worker,args=(repo,reader,stop),name='evaluation-worker',daemon=False); worker.start()
        try: yield
        finally:
            stop.set()
            if worker: worker.join()
    app=FastAPI(title='Quant Research Engine — Evaluation',version='0.4.0',lifespan=lifespan)
    app.add_middleware(BodyLimit)
    @app.exception_handler(ServiceError)
    async def service_error(req,exc): return JSONResponse(exc.as_dict(),status_code=exc.http_status)
    @app.exception_handler(RequestValidationError)
    async def validation_error(req,exc):
        return JSONResponse(dict(code='INVALID_REQUEST',message='Request validation failed',details={'fields':[{'path':'.'.join(map(str,e['loc']))[:160],'type':e['type']} for e in exc.errors()[:20]]}),status_code=422)
    @app.exception_handler(psycopg.Error)
    async def db_error(req,exc):
        LOG.warning('database_error type=%s',type(exc).__name__)
        return JSONResponse(dict(code='DATABASE_UNAVAILABLE',message='Database or published contract unavailable',details={}),status_code=503)
    @app.exception_handler(Exception)
    async def internal_error(req,exc):
        LOG.error('internal_error type=%s',type(exc).__name__)
        return JSONResponse(dict(code='INTERNAL_ERROR',message='Unexpected evaluation error',details={}),status_code=500)
    @app.get('/health/live')
    def live(): return {'status':'ok'}
    @app.get('/health/ready')
    def ready(response:Response):
        if not repo.ready(): raise ServiceError('NOT_READY','Evaluation schema or runtime role not ready',503)
        return {'status':'ok'}
    @app.get('/v1/version')
    def get_version(): return version()
    @app.get('/v1/capabilities')
    def capabilities():
        return {'http_contract':'v1','sql_contract':'v1','metric_sets':['metrics-1'],'packs':['A','B','C'],'research_modes':['strict','price_series'],'features':{'baseline':False,'benchmark':False,'comparisons':True,'backend_metrics':True,'condition_diagnostics':'when published','corporate_action_accounting':False},'limits':{'max_instruments':1000,'max_horizons':10,'max_horizon_sessions':252,'max_comparison_runs':5,'max_body_bytes':MAX_BODY,'db_connections':4,'workers':1,'max_date_range_days':3660},'backend':'numpy+postgresql','implementation':version()}

    def envelope(row,details=False):
        base={k:row[k] for k in ('run_id','status','result_ids','warnings','error')}
        if details: base.update({k:row[k] for k in ('operation','submitted_at','started_at','finished_at','summary')})
        return base

    def submit(op,cmd,response):
        payload=cmd.payload.canonical_payload() if isinstance(cmd.payload,ForwardPayload) else cmd.payload.model_dump(mode='json'); row=repo.by_key(op,cmd.idempotency_key)
        if row is not None:
            if row['request_hash']!=hash_json(payload): raise ServiceError('IDEMPOTENCY_CONFLICT','Idempotency key reused with different payload',409)
        else:
            config=reader.admit(op,payload)
            row=repo.submit(op,cmd.idempotency_key,cmd.request_id,payload,config)
        response.status_code=202 if row['status'] in ('pending','running') else 200
        return envelope(row)

    @app.post('/v1/screening-evaluations',status_code=202,response_model=RunResponse)
    def screen(cmd:Command[ScreeningPayload],response:Response): return submit('screening-evaluations',cmd,response)
    @app.post('/v1/backtest-evaluations',status_code=202,response_model=RunResponse)
    def backtest(cmd:Command[BacktestPayload],response:Response): return submit('backtest-evaluations',cmd,response)
    @app.post('/v1/forward-evaluations',status_code=202,response_model=RunResponse)
    def forward(cmd:Command[ForwardPayload],response:Response): return submit('forward-evaluations',cmd,response)
    @app.post('/v1/comparisons',status_code=202,response_model=RunResponse)
    def comparison(cmd:Command[ComparisonPayload],response:Response): return submit('comparisons',cmd,response)
    @app.get('/v1/runs/by-key')
    def by_key(operation:OPS,idempotency_key:str):
        row=repo.by_key(operation,idempotency_key)
        if row is None: raise ServiceError('RUN_NOT_FOUND','Run not found',404)
        return envelope(row,True)
    @app.get('/v1/runs/{run_id}')
    def run(run_id:UUID):
        row=repo.get(run_id)
        if row is None: raise ServiceError('RUN_NOT_FOUND','Run not found',404)
        return envelope(row,True)
    return app

app=create_app()
