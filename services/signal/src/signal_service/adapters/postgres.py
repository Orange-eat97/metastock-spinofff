"""Durable local jobs and owner-private staging; publication by atomic job state."""
from datetime import date
import logging
import os
from pathlib import Path
from uuid import uuid4
import hashlib
import psycopg
from psycopg.types.json import Jsonb
from .. import __version__
from ..domain.ast import digest,validate_strategy
from ..domain.strategy import canonical_strategy,strategy_hash
from ..domain.errors import ServiceError
from ..application.evaluate import evaluate_symbol
from ..application.screen import screen_rows
from .market_sql import MarketSQL

LOG=logging.getLogger("signal.jobs")
LOCK=0x5349474E414C  # stable S2-specific session lock
LOCKFILE=Path(__file__).resolve().parents[3]/"requirements.lock"
BUILD=os.getenv("SIGNAL_BUILD_ID","development")
DEPENDENCY_DIGEST=hashlib.sha256(LOCKFILE.read_bytes()).hexdigest() if LOCKFILE.exists() else "unavailable"
JOB_COLUMNS="run_id,status,result_ids,warnings,error,operation,submitted_at,started_at,finished_at,summary"

def envelope(row):
    return dict(zip(JOB_COLUMNS.split(","),row))

def day(value):
    return date.fromisoformat(value)

class Postgres:
    def __init__(self,conn,backend=None):
        self.conn=conn
        self.backend=backend
        self.market=MarketSQL(conn)

    def get(self,run_id):
        row=self.conn.execute("SELECT "+JOB_COLUMNS+" FROM signal_private.jobs WHERE run_id=%s",(run_id,)).fetchone()
        if not row:
            raise ServiceError("RUN_NOT_FOUND","run not found",404)
        return envelope(row)

    def by_key(self,operation,key):
        row=self.conn.execute("SELECT "+JOB_COLUMNS+" FROM signal_private.jobs WHERE operation=%s AND idempotency_key=%s",(operation,key)).fetchone()
        if not row:
            raise ServiceError("RUN_NOT_FOUND","run not found",404)
        return envelope(row)

    def strategy(self,version):
        row=self.conn.execute("SELECT strategy_version_id,strategy_id,name,canonical_ast,strategy_hash,semantics_version,created_at "
                              "FROM signal_read.strategy_versions_v1 WHERE strategy_version_id=%s",(version,)).fetchone()
        if not row:
            raise ServiceError("STRATEGY_NOT_FOUND","strategy version not found",404)
        return dict(zip(("strategy_version_id","strategy_id","name","canonical_ast","strategy_hash","semantics_version","created_at"),row))

    def signal(self,run):
        row=self.conn.execute("SELECT signal_run_id,strategy_version_id,market_revision,universe,start_date,end_date,warnings "
                              "FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s",(run,)).fetchone()
        if not row:
            raise ServiceError("SIGNAL_NOT_FOUND","published signal run not found",404)
        return row

    def admit(self,op,p):
        if op=="strategies":
            if p.get("strategy_id") and not self.conn.execute(
                "SELECT 1 FROM signal_read.strategy_versions_v1 WHERE strategy_id=%s LIMIT 1",(p["strategy_id"],)).fetchone():
                raise ServiceError("STRATEGY_NOT_FOUND","strategy ID not found",404)
            validate_strategy(p)
        elif op=="signals":
            self.strategy(p["strategy_version_id"])
            info=self.market.check(p["market_revision"],p["instrument_ids"])
            if day(p["end_date"])>info["published_at"].date():
                raise ServiceError("FUTURE_RANGE","requested end exceeds dataset publication date")
        elif op=="screenings":
            _,version,rev,universe,start,end,_=self.signal(p["signal_run_id"])
            as_of=day(p["as_of"])
            if not start<=as_of<=end:
                raise ServiceError("AS_OF_OUTSIDE_RUN","as_of outside signal run")
            info=self.market.check(rev,universe)
            if not self.market.exact_session(rev,[x[0] for x in info["metadata"].values()],as_of,info["published_at"]):
                raise ServiceError("NOT_COMPLETED_SESSION","as_of is not an exact completed exchange session")
            types=validate_strategy(self.strategy(version)["canonical_ast"])
            if p.get("sort_output") is not None and types.get(p["sort_output"])!="N":
                raise ServiceError("INVALID_SORT_OUTPUT","sort_output must name a numeric output")

    def submit(self,op,request_id,key,p):
        h=digest(p)
        with self.conn.transaction():
            existing=self.conn.execute("SELECT run_id,request_hash FROM signal_private.jobs WHERE operation=%s AND idempotency_key=%s",(op,key)).fetchone()
            if existing:
                if existing[1]!=h:
                    raise ServiceError("IDEMPOTENCY_CONFLICT","key already used for different payload",409)
                return self.get(existing[0]),False
            self.admit(op,p)
            run=uuid4()
            inserted=self.conn.execute(
                "INSERT INTO signal_private.jobs(run_id,operation,idempotency_key,request_id,canonical_payload,request_hash,status) "
                "VALUES (%s,%s,%s,%s,%s,%s,'pending') ON CONFLICT(operation,idempotency_key) DO NOTHING RETURNING run_id",
                (run,op,key,request_id,Jsonb(p),h)).fetchone()
            if inserted:
                return self.get(run),True
            existing=self.conn.execute("SELECT run_id,request_hash FROM signal_private.jobs WHERE operation=%s AND idempotency_key=%s",(op,key)).fetchone()
            if existing[1]!=h:
                raise ServiceError("IDEMPOTENCY_CONFLICT","key already used for different payload",409)
            return self.get(existing[0]),False

    def heartbeat(self,run):
        self.conn.execute("UPDATE signal_private.jobs SET heartbeat_at=now() WHERE run_id=%s AND status='running'",(run,))

    def register(self,run,p):
        strategy_id=p.get("strategy_id") or str(uuid4())
        version=uuid4()
        with self.conn.transaction():
            self.conn.execute("INSERT INTO signal_private.strategies(strategy_id) VALUES (%s) ON CONFLICT DO NOTHING",(strategy_id,))
            self.conn.execute("INSERT INTO signal_private.strategy_versions(strategy_version_id,strategy_id,job_id,name,canonical_ast,strategy_hash,semantics_version) "
                              "VALUES (%s,%s,%s,%s,%s,%s,%s)",(version,strategy_id,run,p["name"],Jsonb(canonical_strategy(p)),strategy_hash(p),p["semantics_version"]))
            self.succeed(run,{"strategy_id":str(strategy_id),"strategy_version_id":str(version)},[],{})
    
    def signals(self,run,p):
        strategy=self.strategy(p["strategy_version_id"])
        rev,ids,start,end=p["market_revision"],p["instrument_ids"],day(p["start_date"]),day(p["end_date"])
        info=self.market.check(rev,ids)
        basis={str(i):info["coverage"][i][2] for i in ids}
        warnings=["FIXED_UNIVERSE_SURVIVORSHIP_RISK"]
        if any(b in ("vendor_split_adjusted","vendor_total_return_adjusted","vendor_reported_unverified") for b in basis.values()):
            warnings.append("RETROSPECTIVE_OR_UNVERIFIED_PRICE_BASIS")
        if any(info["coverage"][i][5]!="verified" for i in ids):
            warnings.append("ACTION_COVERAGE_UNKNOWN")
        if any(info["coverage"][i][4] for i in ids):
            warnings.append("UPSTREAM_COVERAGE_WARNINGS")
        if info["quality_status"] not in ("valid","clean","verified","ok"):
            warnings.append("UPSTREAM_DATA_QUALITY_CHECK_REQUIRED")
        backend={"name":"TA-Lib","wrapper":self.backend.version,"core":self.backend.core_version,"settings":self.backend.settings}
        self.conn.execute("INSERT INTO signal_private.signal_runs(signal_run_id,strategy_version_id,market_revision,universe,start_date,end_date,input_basis,"
                          "implementation_version,semantics_version,config_hash,strategy_hash,diagnostics,backend,build,dependency_digest) "
                          "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                          (run,strategy["strategy_version_id"],rev,Jsonb(ids),start,end,Jsonb(basis),__version__,strategy["semantics_version"],
                           digest(p),strategy["strategy_hash"],p["diagnostics"],Jsonb(backend),BUILD,DEPENDENCY_DIGEST))
        initial={}; coverage={}; counts={"passed":0,"rejected":0,"unavailable":0,"rows":0}; conditions_count=0
        def flush(rows,conditions):
            with self.conn.transaction(),self.conn.cursor() as cur:
                cur.executemany("INSERT INTO signal_private.signal_rows(signal_run_id,instrument_id,session_date,entry_signal,exit_signal,data_status,reason,outputs) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",rows)
                if conditions:
                    cur.executemany("INSERT INTO signal_private.condition_rows(signal_run_id,instrument_id,session_date,node_id,value_bool,value_num,status,reason) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",conditions)
                self.heartbeat(run)
        for batch in self.market.batches(rev,ids,start,end,info):
            for i,dates,fields in batch:
                initial[str(i)]=dates[0].isoformat() if dates else None
                c={"rows":0,"available":0,"missing_bar":0,"warmup":0,"undefined_expression":0}
                rows=[]; conditions=[]
                if dates:
                    for row,diag in evaluate_symbol(strategy["canonical_ast"],dates,fields,start,end,self.backend,p["diagnostics"]):
                        d,e,x,status,why,outputs=row
                        counts["rows"]+=1; c["rows"]+=1
                        if e is None:
                            counts["unavailable"]+=1; c[why]+=1
                        else:
                            counts["passed" if e else "rejected"]+=1; c["available"]+=1
                        rows.append((run,i,d,e,x,status,why,Jsonb(outputs)))
                        conditions.extend((run,i,d,*v) for v in diag)
                        conditions_count+=len(diag)
                        if len(rows)>=500 or len(conditions)>=5000:
                            flush(rows,conditions); rows=[]; conditions=[]
                    if rows: flush(rows,conditions)
                coverage[str(i)]=c
            self.heartbeat(run)
        if not counts["rows"]:
            warnings.append("NO_APPLICABLE_SESSIONS")
        if counts["unavailable"] or any(c["rows"]==0 for c in coverage.values()):
            warnings.append("INCOMPLETE_SIGNAL_COVERAGE")
        with self.conn.transaction():
            actual=self.conn.execute("SELECT count(*) FROM signal_private.signal_rows WHERE signal_run_id=%s",(run,)).fetchone()[0]
            diag_actual=self.conn.execute("SELECT count(*) FROM signal_private.condition_rows WHERE signal_run_id=%s",(run,)).fetchone()[0]
            if actual!=counts["rows"] or diag_actual!=conditions_count or set(initial)!=set(map(str,ids)):
                raise ServiceError("PUBLICATION_INVARIANT","staged output count mismatch",500)
            self.conn.execute("UPDATE signal_private.signal_runs SET initialisation=%s,coverage=%s,warnings=%s WHERE signal_run_id=%s",
                              (Jsonb(initial),Jsonb(coverage),Jsonb(warnings),run))
            counts["available"]=counts["passed"]+counts["rejected"]
            counts["instruments"]=len(ids)
            self.succeed(run,{"signal_run_id":str(run)},warnings,counts)

    def screenings(self,run,p):
        signal,version,_,universe,_,_,warnings=self.signal(p["signal_run_id"])
        as_of=day(p["as_of"])
        strategy=self.strategy(version)["canonical_ast"]
        rows={i:(e,o,r) for i,e,o,r in self.conn.execute("SELECT instrument_id,entry_signal,outputs,reason FROM signal_read.signals_v1 "
                                                        "WHERE signal_run_id=%s AND session_date=%s ORDER BY instrument_id",(signal,as_of))}
        result,counts=screen_rows(universe,rows,as_of,strategy["outputs"],p.get("sort_output"),p["descending"])
        with self.conn.transaction(),self.conn.cursor() as cur:
            cur.execute("INSERT INTO signal_private.screening_runs(screening_run_id,signal_run_id,as_of,counts,warnings,config_hash,implementation_version,build,dependency_digest,sort_output,descending) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (run,signal,as_of,Jsonb(counts),Jsonb(warnings),digest(p),__version__,BUILD,DEPENDENCY_DIGEST,p.get("sort_output"),p["descending"]))
            cur.executemany("INSERT INTO signal_private.screening_rows(screening_run_id,instrument_id,as_of,status,outputs,reason,sort_rank) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            [(run,i,d,s,Jsonb(o),r,rank) for rank,(i,d,s,o,r) in enumerate(result,1)])
            if cur.execute("SELECT count(*) FROM signal_private.screening_rows WHERE screening_run_id=%s",(run,)).fetchone()[0]!=len(universe):
                raise ServiceError("PUBLICATION_INVARIANT","screening count mismatch",500)
            self.succeed(run,{"screening_run_id":str(run)},warnings,counts)

    def succeed(self,run,ids,warnings,summary):
        cur=self.conn.execute("UPDATE signal_private.jobs SET status='succeeded',finished_at=now(),heartbeat_at=now(),result_ids=%s,warnings=%s,summary=%s WHERE run_id=%s AND status='running'",
                              (Jsonb(ids),Jsonb(warnings),Jsonb(summary),run))
        if cur.rowcount!=1: raise ServiceError("PUBLICATION_INVARIANT","job is not running",500)

    def fail(self,run,error):
        self.conn.execute("UPDATE signal_private.jobs SET status='failed',finished_at=now(),error=%s WHERE run_id=%s AND status='running'",(Jsonb(error),run))

    def work(self,stop):
        if not self.conn.execute("SELECT pg_try_advisory_lock(%s)",(LOCK,)).fetchone()[0]:
            return
        token=uuid4()
        try:
            self.conn.execute("UPDATE signal_private.jobs SET status='failed',finished_at=now(),error=%s WHERE status='running'",
                              (Jsonb({"code":"WORKER_LOST","message":"previous worker disconnected","details":{}}),))
            while not stop.is_set():
                with self.conn.transaction():
                    job=self.conn.execute("SELECT run_id,operation,canonical_payload FROM signal_private.jobs WHERE status='pending' "
                                          "ORDER BY submitted_at,run_id FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
                    if job:
                        self.conn.execute("UPDATE signal_private.jobs SET status='running',worker_token=%s,started_at=now(),heartbeat_at=now() WHERE run_id=%s",(token,job[0]))
                if not job:
                    stop.wait(.25); continue
                run,op,p=job
                LOG.info("job_started run_id=%s operation=%s",run,op)
                try:
                    {"strategies":self.register,"signals":self.signals,"screenings":self.screenings}[op](run,p)
                except psycopg.OperationalError:
                    raise
                except ServiceError as exc:
                    self.fail(run,exc.body)
                except Exception as exc:
                    LOG.error("job_failed run_id=%s exception_type=%s",run,type(exc).__name__)
                    self.fail(run,{"code":"INTERNAL_ERROR","message":"signal computation failed","details":{}})
                LOG.info("job_finished run_id=%s",run)
        finally:
            if not self.conn.closed:
                self.conn.execute("SELECT pg_advisory_unlock(%s)",(LOCK,))
