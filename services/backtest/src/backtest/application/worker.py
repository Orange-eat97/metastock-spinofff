import logging
import signal
import time
from uuid import uuid4
from ..domain.execution import Payload,Fault
from ..adapters.postgres import db,Repository
from ..adapters.market_signal_sql import MarketSignalReader
from ..adapters.backtesting_py import BacktestingPy
from .simulate import simulate
from ..compatibility import spike

LOG=logging.getLogger(__name__)
LOCK=81304003

def main():
    logging.basicConfig(level=logging.INFO)
    stop=False
    def shutdown(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    # Do not process jobs if the installed library fails compatibility.
    spike()
    token=uuid4()
    with db() as conn:
        if not conn.execute("SELECT pg_try_advisory_lock(%s) AS acquired",(LOCK,)).fetchone()["acquired"]:
            raise SystemExit("Backtest worker already active")
        repo=Repository(conn)
        repo.recover()
        while not stop:
            job=repo.claim(token)
            if not job:
                time.sleep(0.5)
                continue
            run=job["run_id"]
            LOG.info("backtest started run_id=%s",run)
            try:
                simulate(run,Payload.model_validate(job["canonical_payload"]),MarketSignalReader(conn),repo,BacktestingPy())
            except Fault as exc:
                repo.fail(run,exc.json())
            except Exception:
                LOG.error("Backtest failed run_id=%s",run)
                repo.fail(run,dict(code="BACKTEST_FAILED",message="Simulation or persistence failed",details={}))
            LOG.info("backtest finished run_id=%s",run)

if __name__=="__main__":
    main()
