import json
import os
from pathlib import Path
from hashlib import sha256
from decimal import Decimal
from uuid import uuid4
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .. import VERSION,BACKEND_VERSION
from ..domain.execution import Fault,canonical,digest,EXECUTION_SEMANTICS_BY_MODE
from ..domain.quality import publication_warnings
from ..domain.events import money

def db():
    return connect(os.environ["BACKTEST_DATABASE_URL"],autocommit=True,row_factory=dict_row,connect_timeout=5,
        options="-c statement_timeout=60000 -c lock_timeout=5000")

def jsonb(obj):
    return Jsonb(json.loads(json.dumps(obj,default=str,allow_nan=False)))

def versions():
    lock=Path(__file__).resolve().parents[3]/"requirements.lock"
    return dict(build=os.getenv("BACKTEST_BUILD","unversioned"),
        dependency_digest=sha256(lock.read_bytes()).hexdigest() if lock.is_file() else "unavailable",
        implementation_version=VERSION,backend_version=BACKEND_VERSION)

JOB_COLS="run_id,operation,status,submitted_at,started_at,finished_at,heartbeat_at,result_ids,warnings,error,summary,request_hash"
class Repository:
    def __init__(self,conn):
        self.conn=conn

    def by_key(self,key):
        return self.conn.execute("SELECT "+JOB_COLS+" FROM backtest_private.jobs WHERE operation='backtests' AND idempotency_key=%s",(key,)).fetchone()

    def get(self,run):
        return self.conn.execute("SELECT "+JOB_COLS+" FROM backtest_private.jobs WHERE run_id=%s",(run,)).fetchone()

    def replay(self,key,payload_hash):
        existing=self.by_key(key)
        if existing and existing["request_hash"]!=payload_hash:
            raise Fault("IDEMPOTENCY_CONFLICT","Key already used with a different payload")
        return existing

    def submit(self,envelope):
        p=canonical(envelope.payload)
        h=digest(p)
        self.conn.execute("""INSERT INTO backtest_private.jobs(run_id,operation,idempotency_key,request_id,canonical_payload,request_hash,status)
          VALUES (%s,'backtests',%s,%s,%s,%s,'pending') ON CONFLICT(operation,idempotency_key) DO NOTHING""",
          (uuid4(),envelope.idempotency_key,envelope.request_id,jsonb(p),h))
        return self.replay(envelope.idempotency_key,h)

    def recover(self):
        self.conn.execute("""UPDATE backtest_private.jobs SET status='failed',finished_at=now(),error=%s
            WHERE status='running'""",(jsonb(dict(code="WORKER_LOST",message="Previous worker session ended",details={})),))

    def claim(self,token):
        with self.conn.transaction():
            return self.conn.execute("""WITH next AS (SELECT run_id FROM backtest_private.jobs WHERE status='pending'
                ORDER BY submitted_at,run_id FOR UPDATE SKIP LOCKED LIMIT 1)
                UPDATE backtest_private.jobs j SET status='running',worker_token=%s,started_at=now(),heartbeat_at=now()
                FROM next WHERE j.run_id=next.run_id RETURNING j.run_id,j.canonical_payload""",(token,)).fetchone()

    def heartbeat(self,run):
        self.conn.execute("UPDATE backtest_private.jobs SET heartbeat_at=now() WHERE run_id=%s AND status='running'",(run,))

    def fail(self,run,error):
        self.conn.execute("""UPDATE backtest_private.jobs SET status='failed',finished_at=now(),error=%s
            WHERE run_id=%s AND status='running'""",(jsonb(error),run))

    def _insert(self,table,rows):
        # Only internal constant names and keys, never request-controlled.
        from psycopg import sql
        if not rows:
            return
        keys=list(rows[0])
        stmt=sql.SQL("INSERT INTO backtest_private.{} ({}) VALUES ({})").format(
            sql.Identifier(table),sql.SQL(",").join(map(sql.Identifier,keys)),sql.SQL(",").join(sql.Placeholder()*len(keys)))
        def adapt(v):
            if isinstance(v,Decimal):
                return money(v)
            if isinstance(v,(dict,list)):
                return jsonb(v)
            return v
        with self.conn.cursor() as cur:
            cur.executemany(stmt,([adapt(r[k]) for k in keys] for r in rows))

    def unavailable(self,run,instrument,reason,initial_cash,*,warnings=None,basis=None):
        row = dict(backtest_run_id=run,instrument_id=instrument,status="unavailable",
                   reason=reason,initial_cash=initial_cash,warnings=[] if warnings is None else warnings)
        if basis is not None:
            row["price_basis"] = basis
        self._insert("instrument_results",[row])

    def stage(self,run,instrument,result,basis):
        keys=dict(backtest_run_id=run,instrument_id=instrument)
        with self.conn.transaction():
            self._insert("instrument_results",[dict(**keys,**result.final,warnings=result.warnings,price_basis=basis)])
            for table in ("orders","fills","trades","equity"):
                self._insert(table,[dict(**keys,**row) for row in getattr(result,table)])

    def publish(self,run,p,manifest,summary):
        with self.conn.transaction():
            actual=self.conn.execute("""SELECT status,count(*) AS n FROM backtest_private.instrument_results
                WHERE backtest_run_id=%s GROUP BY status""",(run,)).fetchall()
            counts={r["status"]:r["n"] for r in actual}
            if any(counts.get(k,0)!=summary[k] for k in ("succeeded","unavailable")):
                raise RuntimeError("Staged instrument count mismatch")
            invalid=self.conn.execute("""SELECT count(*) AS n FROM backtest_private.instrument_results i
              WHERE i.backtest_run_id=%s AND ((i.status='succeeded' AND NOT EXISTS
                (SELECT 1 FROM backtest_private.equity e WHERE e.backtest_run_id=i.backtest_run_id AND e.instrument_id=i.instrument_id))
              OR (i.status='unavailable' AND EXISTS
                (SELECT 1 FROM backtest_private.equity e WHERE e.backtest_run_id=i.backtest_run_id AND e.instrument_id=i.instrument_id)))""",(run,)).fetchone()
            if invalid["n"]:
                raise RuntimeError("Invalid staged equity")
            warnings=publication_warnings(p.execution.research_mode,manifest,summary["partial"])
            cfg=canonical(p.execution)
            self._insert("runs",[dict(backtest_run_id=run,signal_run_id=p.signal_run_id,market_revision=p.market_revision,
                start_date=p.start_date,end_date=p.end_date,execution_config=cfg,config_hash=digest(cfg),
                execution_semantics=EXECUTION_SEMANTICS_BY_MODE[p.execution.research_mode],currency="USD",warnings=warnings,summary=summary,
                input_manifest=manifest,**versions())])
            cur=self.conn.execute("""UPDATE backtest_private.jobs SET status='succeeded',finished_at=now(),
                result_ids=%s,warnings=%s,summary=%s WHERE run_id=%s AND status='running'""",
                (jsonb(dict(backtest_run_id=str(run))),jsonb(warnings),jsonb(summary),run))
            if cur.rowcount!=1:
                raise RuntimeError("Job not running")
