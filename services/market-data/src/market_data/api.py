from contextlib import asynccontextmanager
from datetime import date
from threading import Event,Thread
from typing import Literal
from uuid import UUID
import os,importlib.util
from fastapi import FastAPI,Request,Query
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel,ConfigDict,Field,model_validator
from psycopg import OperationalError
from .domain import Fault,BASES,ticker
from .action_policy import canonical_ingestion_payload
from .providers import YAHOO_EXCHANGES
from .repository import db,submit
from .worker import worker
class Model(BaseModel): model_config=ConfigDict(extra='forbid')
class Import(Model):
    file_ref:str=Field(min_length=1,max_length=512); source:str=Field(min_length=1,max_length=100)
    exchange:Literal['XNYS','XNAS','XASE','ARCX']; currency:Literal['USD']; price_basis:Literal['raw_verified','vendor_split_adjusted','vendor_total_return_adjusted','vendor_reported_unverified']
    column_mapping:dict[str,str]=Field(default_factory=dict); action_coverage:Literal['unknown','verified']='unknown'; actions_file_ref:str|None=None
    @model_validator(mode='after')
    def validate_basis(self):
        if self.action_coverage!='unknown' or self.actions_file_ref or self.price_basis=='raw_verified' or self.source in ('fixture','yahoo'): raise ValueError('Verified CSV basis, reserved provider sources and action files are not supported; use the built-in fixture for verified data')
        return self
class Ingest(Model):
    provider:Literal['fixture','yahoo']; tickers:list[str]=Field(min_length=1,max_length=1000); start_date:date|None=None; end_date:date|None=None; mode:Literal['backfill','refresh','repair']='backfill'
    action_policy:Literal['refuse','allow_reported']='refuse'
    @model_validator(mode='after')
    def normalize(self):
        if self.action_policy == 'allow_reported' and self.provider != 'yahoo':
            raise ValueError('allow_reported is Yahoo-only')
        self.tickers=sorted(set(ticker(t) for t in self.tickers))
        if self.mode=='repair' and (not self.start_date or not self.end_date): raise ValueError('Repair needs both dates')
        if self.start_date and self.end_date and self.start_date>self.end_date: raise ValueError('Invalid range')
        return self
class Publication(Model):
    ingest_run_ids:list[UUID]=Field(min_length=1,max_length=100); expected_parent_revision:int|None=Field(ge=1); allow_partial:bool=False
class Envelope(Model): request_id:UUID; idempotency_key:str=Field(min_length=1,max_length=200)
class ImportJob(Envelope): payload:Import
class IngestJob(Envelope): payload:Ingest
class PublishJob(Envelope): payload:Publication
@asynccontextmanager
async def lifespan(app):
    stop=Event(); t=Thread(target=worker,args=(stop,),daemon=True); t.start()
    yield
    stop.set(); t.join(timeout=20)
app=FastAPI(title='Market Data Service',version='0.4.0',lifespan=lifespan)
@app.exception_handler(Fault)
async def fault_handler(request,exc): return JSONResponse(status_code=exc.status,content={'error':exc.error})
@app.exception_handler(OperationalError)
async def db_error(request,exc): return JSONResponse(status_code=503,content={'error':{'code':'DATABASE_UNAVAILABLE','message':'Database unavailable','details':{}}})
@app.get('/health/live')
def live(): return {'status':'ok'}
@app.get('/health/ready')
def ready():
    with db() as c: c.execute('SELECT version FROM schema_version WHERE version=1').fetchone() or (_ for _ in ()).throw(Fault('MIGRATION_REQUIRED','Migration missing',503))
    return {'status':'ok'}
@app.get('/v1/version')
def version(): return {'implementation_version':'0.4.0','build':os.getenv('BUILD_ID','development'),'dependency_digest':os.getenv('LOCK_DIGEST','unverified')}
@app.get('/v1/capabilities')
def capabilities(): return {'contract_version':'1','providers':['csv','fixture']+(['yahoo'] if importlib.util.find_spec('yfinance') else []),'price_bases':list(BASES),'verified_actions':'fixture_only','refresh':True,'refresh_preview':False,'provider_limits':{'yahoo':{'exchange':'XNYS','basis':'vendor_reported_unverified','action_policy':'refuse','action_policies':['refuse','allow_reported'],'exchanges':sorted(set(YAHOO_EXCHANGES.values())),'identity':'provisional'}},'action_import':False,'max_universe':1000}
def envelope(row,detail=False):
    keys=['run_id','status','result_ids','warnings','error']+(['operation','submitted_at','started_at','finished_at','summary'] if detail else [])
    return jsonable_encoder({k:row[k] for k in keys})
def enqueue(op,body):
    p=body.payload.model_dump(mode='json')
    if op=='ingestions':
        p=canonical_ingestion_payload(p)
    row,created=submit(op,body.request_id,body.idempotency_key,p)
    return JSONResponse(status_code=202 if created or row['status'] in ('pending','running') else 200,content=envelope(row))
@app.post('/v1/imports',status_code=202)
def imports(body:ImportJob): return enqueue('imports',body)
@app.post('/v1/ingestions',status_code=202)
def ingestions(body:IngestJob):
    return enqueue('ingestions',body)
@app.post('/v1/publications',status_code=202)
def publications(body:PublishJob): return enqueue('publications',body)
def found(row):
    if row is None: raise Fault('NOT_FOUND','Resource not found',404)
    return row
@app.get('/v1/runs/by-key')
def by_key(operation:str,idempotency_key:str):
    with db() as c: return envelope(found(c.execute('SELECT * FROM jobs WHERE operation=%s AND idempotency_key=%s',(operation,idempotency_key)).fetchone()),True)
@app.get('/v1/runs/{run_id}')
def run(run_id:UUID):
    with db() as c: return envelope(found(c.execute('SELECT * FROM jobs WHERE run_id=%s',(run_id,)).fetchone()),True)
@app.get('/v1/datasets/head')
def head():
    with db() as c: return found(c.execute('SELECT * FROM market_read.published_datasets_v1 ORDER BY revision DESC LIMIT 1').fetchone())
@app.get('/v1/datasets/{revision}')
def dataset(revision:int):
    with db() as c: return found(c.execute('SELECT * FROM market_read.published_datasets_v1 WHERE revision=%s',(revision,)).fetchone())
@app.get('/v1/quality/{quality_id}')
def quality(quality_id:UUID):
    with db() as c: return found(c.execute('SELECT report FROM quality_reports WHERE quality_report_id=%s',(quality_id,)).fetchone())
@app.get('/v1/instruments')
def instruments(revision:int,ticker:str|None=None,limit:int=Query(100,ge=1,le=100),cursor:int=0):
    with db() as c:
        found(c.execute('SELECT revision FROM dataset_revisions WHERE revision=%s',(revision,)).fetchone())
        rows=c.execute('SELECT instrument_id,ticker,exchange,currency,instrument_type,listed_on,delisted_on FROM market_read.instruments_v1 WHERE valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev) AND (%s::text IS NULL OR ticker=%s) AND instrument_id>%s ORDER BY instrument_id LIMIT %s',(revision,revision,ticker,ticker,cursor,limit+1)).fetchall()
        if ticker and len(rows)>1: raise Fault('AMBIGUOUS_TICKER','Ticker maps to multiple instruments',409)
        return {'items':rows[:limit],'next_cursor':rows[limit-1]['instrument_id'] if len(rows)>limit else None}
