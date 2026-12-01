"""Submit an S4 forward job and return once private evidence is staged."""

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
    parser.add_argument("--evaluation-url", default="http://127.0.0.1:8004")
    args = parser.parse_args()
    dsn = os.getenv("EVALUATION_DATABASE_URL")
    if not dsn:
        parser.error("EVALUATION_DATABASE_URL is required")

    key = str(uuid4())
    payload = {
        "signal_run_id": args.signal_run_id,
        "metric_set_version": "metrics-1",
        "start_date": "2024-07-01",
        "end_date": "2024-07-29",
        "horizons": [1, 5, 10, 20],
        "baseline": False,
    }
    envelope = {
        "request_id": str(uuid4()),
        "idempotency_key": key,
        "payload": payload,
    }
    request = Request(
        args.evaluation_url.rstrip("/") + "/v1/forward-evaluations",
        data=json.dumps(envelope).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        accepted = json.load(response)
    run_id = accepted["run_id"]

    deadline = time.monotonic() + 30
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        while time.monotonic() < deadline:
            state = conn.execute(
                """SELECT j.status,
                       (SELECT count(*) FROM evaluation_private.metrics m
                        WHERE m.evaluation_run_id=j.run_id) AS metrics,
                       (SELECT count(*) FROM evaluation_private.forward_events e
                        WHERE e.evaluation_run_id=j.run_id) AS events
                   FROM evaluation_private.jobs j WHERE j.run_id=%s""",
                (run_id,),
            ).fetchone()
            if (
                state
                and state["status"] == "running"
                and (state["metrics"] > 0 or state["events"] > 0)
            ):
                print(
                    json.dumps(
                        {
                            "run_id": run_id,
                            "idempotency_key": key,
                            "payload": payload,
                            "private_metric_rows": state["metrics"],
                            "private_event_rows": state["events"],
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
