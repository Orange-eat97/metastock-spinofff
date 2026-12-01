"""Submit an S3 job and return immediately after private staging is visible.

An integration lead holds the publication table lock before running this helper
and kills the disposable worker immediately after it exits. This script neither
kills processes nor mutates job state directly.
"""

import argparse
import json
import os
import time
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--signal-run-id", required=True)
    parser.add_argument("--revision", type=int, required=True)
    parser.add_argument("--backtest-url", default="http://127.0.0.1:8003")
    args = parser.parse_args()
    dsn = os.getenv("BACKTEST_DATABASE_URL")
    if not dsn:
        parser.error("BACKTEST_DATABASE_URL is required")

    key = str(uuid4())
    payload = {
        "signal_run_id": args.signal_run_id,
        "market_revision": args.revision,
        "start_date": "2024-07-01",
        "end_date": "2024-07-03",
        "execution": {
            "initial_cash": "1000",
            "quantity": 10,
            "use_exit_signal": True,
        },
    }
    envelope = {
        "request_id": str(uuid4()),
        "idempotency_key": key,
        "payload": payload,
    }
    request = Request(
        args.backtest_url.rstrip("/") + "/v1/backtests",
        data=json.dumps(envelope).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        accepted = json.load(response)
    run_id = accepted["run_id"]

    deadline = time.monotonic() + 20
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        while time.monotonic() < deadline:
            state = conn.execute(
                """SELECT j.status,
                       (SELECT count(*) FROM backtest_private.instrument_results r
                        WHERE r.backtest_run_id=j.run_id) AS staged
                   FROM backtest_private.jobs j WHERE j.run_id=%s""",
                (run_id,),
            ).fetchone()
            if state and state["status"] == "running" and state["staged"] > 0:
                # The integration lead holds ACCESS EXCLUSIVE on the manifest
                # table, so publication cannot complete. Do not query the
                # public view here: that SELECT would itself wait on the lock.
                print(
                    json.dumps(
                        {
                            "run_id": run_id,
                            "idempotency_key": key,
                            "payload": payload,
                            "private_staged_rows": state["staged"],
                        },
                        sort_keys=True,
                    ),
                    flush=True,
                )
                return
            if state and state["status"] == "failed":
                raise SystemExit(f"job failed before termination: {state}")
            time.sleep(0.01)
    raise SystemExit("job did not reach private staging before the deadline")


if __name__ == "__main__":
    main()
