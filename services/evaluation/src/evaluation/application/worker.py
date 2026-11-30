import logging
from uuid import uuid4
import psycopg
from ..domain.errors import ServiceError
from . import evaluate_screening,evaluate_backtest,evaluate_forward,compare

LOG=logging.getLogger('evaluation.worker')
HANDLERS={'screening-evaluations':evaluate_screening.evaluate,'backtest-evaluations':evaluate_backtest.evaluate,'forward-evaluations':evaluate_forward.evaluate,'comparisons':compare.evaluate}


def run_worker(repo,reader,stop,poll=0.5):
    """One DB-leased worker, including across duplicate service processes."""
    while not stop.is_set():
        try:
            with repo.worker_lease() as conn:
                if conn is None:
                    stop.wait(poll); continue
                token=uuid4()
                while not stop.is_set():
                    job=repo.claim(conn,token)
                    if job is None:
                        stop.wait(poll); continue
                    rid=job['run_id']; LOG.info('job_started run_id=%s operation=%s',rid,job['operation'])
                    try:
                        result=HANDLERS[job['operation']](job,reader,repo,lambda:repo.heartbeat(conn,rid,token))
                        repo.publish(conn,job,*result)
                        LOG.info('job_succeeded run_id=%s',rid)
                    except ServiceError as exc:
                        repo.fail(conn,job,exc.as_dict()); LOG.warning('job_failed run_id=%s code=%s',rid,exc.code)
                    except psycopg.OperationalError:
                        # A broken lease is recovered only after the next worker acquires the lock.
                        raise
                    except ValueError:
                        repo.fail(conn,job,dict(code='INVALID_ARTIFACT',message='Published input failed validation',details={}))
                        LOG.warning('job_failed run_id=%s code=INVALID_ARTIFACT',rid)
                    except Exception:
                        repo.fail(conn,job,dict(code='INTERNAL_ERROR',message='Evaluation failed',details={}))
                        LOG.error('job_failed run_id=%s code=INTERNAL_ERROR',rid)
        except (psycopg.Error,ServiceError):
            LOG.warning('worker_database_unavailable')
            stop.wait(max(poll,2))
