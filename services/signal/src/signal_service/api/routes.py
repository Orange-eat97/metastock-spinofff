import logging
import os
import threading
from contextlib import asynccontextmanager
import numpy as np
from uuid import UUID
from typing import Literal
import psycopg
from fastapi import FastAPI,Depends,Request,Response,Query
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from .. import __version__
from ..domain.ast import Invalid
from ..domain.errors import ServiceError
from ..domain.function_spec import SEMANTICS,SEMANTICS_VERSIONS,FIELDS,registry,period_minimum
from ..adapters.postgres import Postgres,BUILD,DEPENDENCY_DIGEST
from ..adapters.talib_indicators import TalibBackend
from .models import Command,Strategy,Signals,Screening,Run

LOG=logging.getLogger("signal.api")
SLOTS=threading.BoundedSemaphore(3) # three HTTP connections + one worker
OPS=Literal["strategies","signals","screenings"]

def connect():
    dsn=os.environ.get("SIGNAL_DATABASE_URL")
    if not dsn:
        raise ServiceError("DATABASE_UNCONFIGURED","signal database URL is not configured",503)
    return psycopg.connect(dsn,autocommit=True,connect_timeout=5)

def worker(stop):
    while not stop.is_set():
        try:
            with connect() as conn:
                Postgres(conn,TalibBackend()).work(stop)
        except Exception as exc:
            LOG.error("worker_unavailable exception_type=%s",type(exc).__name__)
        stop.wait(1)

@asynccontextmanager
async def lifespan(app):
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop=threading.Event()
    thread=threading.Thread(target=worker,args=(stop,),daemon=True,name="signal-worker")
    thread.start()
    yield
    stop.set()
    # Active job finishes at its current transaction boundary; no false cancellation.
    thread.join(timeout=10)

class BodyLimit:
    def __init__(self,app,max_bytes=65536):
        self.app=app
        self.max_bytes=max_bytes
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"]!="POST":
            return await self.app(scope,receive,send)
        body=bytearray()
        while True:
            msg=await receive()
            if msg["type"]=="http.disconnect":
                return
            body.extend(msg.get("body",b""))
            if len(body)>self.max_bytes:
                return await JSONResponse(status_code=413,content={"code":"REQUEST_TOO_LARGE","message":"request exceeds 64 KiB","details":{}})(scope,receive,send)
            if not msg.get("more_body",False):
                break
        sent=False
        async def replay():
            nonlocal sent
            if not sent:
                sent=True
                return {"type":"http.request","body":bytes(body),"more_body":False}
            return await receive()
        await self.app(scope,replay,send)

app=FastAPI(title="Quant Research Signal Service",version=__version__,lifespan=lifespan)
app.add_middleware(BodyLimit)

@app.exception_handler(ServiceError)
async def service_error(request,exc):
    return JSONResponse(status_code=exc.status,content=exc.body)

@app.exception_handler(Invalid)
async def invalid_ast(request,exc):
    return JSONResponse(status_code=422,content={"code":"INVALID_AST","message":str(exc),"details":{"path":exc.path}})

@app.exception_handler(RequestValidationError)
async def invalid_request(request,exc):
    errors=[{"path":".".join(map(str,e["loc"])),"type":e["type"]} for e in exc.errors()[:20]]
    return JSONResponse(status_code=422,content={"code":"INVALID_REQUEST","message":"request validation failed","details":{"fields":errors}})

@app.exception_handler(psycopg.OperationalError)
async def database_error(request,exc):
    return JSONResponse(status_code=503,content={"code":"DATABASE_UNAVAILABLE","message":"signal database temporarily unavailable","details":{}})

@app.exception_handler(Exception)
async def unexpected(request,exc):
    LOG.error("request_failed exception_type=%s",type(exc).__name__)
    return JSONResponse(status_code=500,content={"code":"INTERNAL_ERROR","message":"unexpected signal service failure","details":{}})

def repository():
    if not SLOTS.acquire(timeout=5):
        raise ServiceError("DATABASE_BUSY","signal connections busy",503)
    try:
        with connect() as conn:
            yield Postgres(conn)
    finally:
        SLOTS.release()

@app.get("/health/live")
def live():
    return {"status":"ok"}

@app.get("/health/ready")
def ready(repo=Depends(repository)):
    try:
        row=repo.conn.execute("SELECT version FROM signal_private.schema_version WHERE version=1").fetchone()
    except (psycopg.errors.UndefinedTable,psycopg.errors.InvalidSchemaName,psycopg.errors.InsufficientPrivilege):
        raise ServiceError("MIGRATION_REQUIRED","signal migration or grants missing",503)
    if not row:
        raise ServiceError("MIGRATION_REQUIRED","signal migration missing",503)
    return {"status":"ready"}

@app.get("/v1/version")
def version():
    return {"implementation_version":__version__,"build":BUILD,"dependency_digest":DEPENDENCY_DIGEST,
            "backend":{"name":"TA-Lib","wrapper":TalibBackend.version,"core":TalibBackend.core_version,"settings":TalibBackend.settings}}

@app.get("/v1/capabilities")
def capabilities():
    return {**version(),"http_contract":"v1","sql_contract":"v1","semantics_versions":list(SEMANTICS_VERSIONS),
            "fields":FIELDS,"features":{"diagnostics":True,"screening":True,"formula_parser":False,"custom_functions":False},
            "limits":{"nodes":256,"depth":24,"period":2000,"instruments":1000,"date_range_days":3660,"request_bytes":65536,"active_jobs":1}}

@app.get("/v1/functions")
def functions(limit:int=Query(50,ge=1,le=100),cursor:str|None=Query(None,max_length=64),backend:Literal["numpy","talib"]|None=None,
              semantics_version:Literal["explorer-1","explorer-2"]=SEMANTICS):
    specs=registry(semantics_version)
    names=sorted(n for n,s in specs.items() if backend is None or s["backend"]==backend)
    if cursor is not None:
        if cursor not in names: raise ServiceError("INVALID_CURSOR","unknown function cursor")
        names=[n for n in names if n>cursor]
    selected=names[:limit]
    items=[]
    for n in selected:
        s=specs[n]
        params=[]
        for idx,typ in enumerate(s["arguments"]):
            if typ in ("I","L","P"):
                low=period_minimum(n,idx,typ,s)
                params.append({"index":idx,"literal_only":True,"minimum":low if typ!="P" else 0,"exclusive_minimum":typ=="P","maximum":2000,"integer":typ!="P"})
        items.append({**s,"parameters":params,"backend_version":TalibBackend.version if s["backend"]=="talib" else np.__version__,
                      "constraints":["fast < slow"] if n.startswith("macd_") else []})
    return {"items":items,"next_cursor":selected[-1] if len(names)>limit else None}

def submit(op,cmd,response,repo):
    p=cmd.payload.model_dump(mode="json")
    result,created=repo.submit(op,cmd.request_id,cmd.idempotency_key,p)
    response.status_code=202 if created or result["status"] in ("pending","running") else 200
    return result

@app.post("/v1/strategies",status_code=202,response_model=Run)
def register(cmd:Command[Strategy],response:Response,repo=Depends(repository)):
    return submit("strategies",cmd,response,repo)

@app.post("/v1/signals",status_code=202,response_model=Run)
def signals(cmd:Command[Signals],response:Response,repo=Depends(repository)):
    return submit("signals",cmd,response,repo)

@app.post("/v1/screenings",status_code=202,response_model=Run)
def screenings(cmd:Command[Screening],response:Response,repo=Depends(repository)):
    return submit("screenings",cmd,response,repo)

@app.get("/v1/runs/by-key",response_model=Run)
def by_key(operation:OPS,idempotency_key:str=Query(min_length=1,max_length=128),repo=Depends(repository)):
    return repo.by_key(operation,idempotency_key)

@app.get("/v1/runs/{run_id}",response_model=Run)
def run(run_id:UUID,repo=Depends(repository)):
    return repo.get(run_id)

@app.get("/v1/strategies")
def strategies(limit:int=Query(50,ge=1,le=100),cursor:UUID|None=None,latest:bool=False,repo=Depends(repository)):
    cols="strategy_version_id,strategy_id,name,strategy_hash,semantics_version,created_at"
    base="SELECT "+cols+" FROM signal_read.strategy_versions_v1"
    if latest:
        base="SELECT DISTINCT ON (strategy_id) "+cols+" FROM signal_read.strategy_versions_v1 ORDER BY strategy_id,created_at DESC,strategy_version_id DESC"
    rows=repo.conn.execute("SELECT "+cols+" FROM ("+base+") s WHERE (%s::uuid IS NULL OR strategy_version_id>%s::uuid) ORDER BY strategy_version_id LIMIT %s",
                           (cursor,cursor,limit+1)).fetchall()
    items=[dict(zip(cols.split(","),r)) for r in rows[:limit]]
    return {"items":items,"next_cursor":items[-1]["strategy_version_id"] if len(rows)>limit else None}

@app.get("/v1/strategies/{strategy_version_id}")
def get_strategy(strategy_version_id:UUID,repo=Depends(repository)):
    return repo.strategy(strategy_version_id)

@app.get("/v1/screenings/{screening_run_id}/summary")
def screening_summary(screening_run_id:UUID,repo=Depends(repository)):
    r=repo.conn.execute("SELECT screening_run_id,signal_run_id,as_of,counts,warnings FROM signal_read.screening_runs_v1 WHERE screening_run_id=%s",(screening_run_id,)).fetchone()
    if not r: raise ServiceError("SCREENING_NOT_FOUND","published screening not found",404)
    return dict(zip(("screening_run_id","signal_run_id","as_of","counts","warnings"),r))
