from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from uuid import UUID
from psycopg import Error
from .. import SEMANTICS
from ..domain.execution import Envelope,Fault,EXECUTION_SEMANTICS_BY_MODE
from ..adapters.postgres import db,Repository,versions
from ..adapters.market_signal_sql import MarketSignalReader
from ..application.admit import admit

app=FastAPI(title="Backtesting Service",version="0.1.0")

def error(code,message,status):
    return JSONResponse(status_code=status,content={"code":code,"message":message,"details":{}})

class BodyLimit:
    def __init__(self,app):
        self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"]!="POST":
            return await self.app(scope,receive,send)
        body=bytearray()
        while True:
            msg=await receive()
            if msg["type"]=="http.disconnect":
                return
            body.extend(msg.get("body",b""))
            if len(body)>65536:
                return await error("REQUEST_TOO_LARGE","Maximum 64 KiB",413)(scope,receive,send)
            if not msg.get("more_body",False):
                break
        async def replay():
            nonlocal body
            data=bytes(body)
            body.clear()
            return {"type":"http.request","body":data,"more_body":False}
        return await self.app(scope,replay,send)
app.add_middleware(BodyLimit)

@app.exception_handler(Fault)
async def fault_handler(request:Request,exc:Fault):
    return JSONResponse(status_code=exc.status,content=exc.json())
@app.exception_handler(RequestValidationError)
async def validation_handler(request,exc):
    return error("INVALID_REQUEST","Request does not satisfy schema",422)
@app.exception_handler(Error)
async def db_handler(request,exc):
    return error("DATABASE_UNAVAILABLE","Database operation failed",503)

def response(row,submit=False):
    if not row:
        raise Fault("RUN_NOT_FOUND","Run not found",404)
    row=dict(row)
    row.pop("request_hash",None)
    code=202 if submit and row["status"] in ("pending","running") else 200
    return JSONResponse(status_code=code,content=jsonable_encoder(row))

@app.get("/health/live")
def live():
    return {"status":"ok"}
@app.get("/health/ready")
def ready():
    with db() as conn:
        conn.execute("SELECT run_id FROM backtest_private.jobs LIMIT 0")
        conn.execute("SELECT backtest_run_id FROM backtest_read.runs_v1 LIMIT 0")
    return {"status":"ready"}
@app.get("/v1/version")
def version():
    return versions()
@app.get("/v1/capabilities")
def capabilities():
    return dict(contract_version="v1",execution_semantics=SEMANTICS,**versions(),mode="independent_long",
        research_modes=list(EXECUTION_SEMANTICS_BY_MODE),execution_semantics_by_mode=dict(EXECUTION_SEMANTICS_BY_MODE),
        fill_policy="next_session_open",end_policy="mark_to_market",quantity="fixed_whole_shares",
        target_return=True,explicit_exit=True,holding_limit=True,nonzero_costs=False,
        corporate_actions=False,zero_volume=False,partial_universe=True,batch=False,limits=dict(instruments=1000,days=3660,request_bytes=65536))

@app.post("/v1/backtests",status_code=202)
def submit(envelope:Envelope):
    with db() as conn:
        return response(admit(envelope,MarketSignalReader(conn),Repository(conn)),True)

@app.get("/v1/runs/by-key")
def by_key(operation:str,idempotency_key:str):
    if operation!="backtests":
        raise Fault("INVALID_OPERATION","Expected backtests",422)
    with db() as conn:
        return response(Repository(conn).by_key(idempotency_key))

@app.get("/v1/runs/{run_id}")
def get(run_id:UUID):
    with db() as conn:
        return response(Repository(conn).get(run_id))
