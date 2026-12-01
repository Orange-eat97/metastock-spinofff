"""S4 must evaluate published SQL while every upstream HTTP service is down."""

import os
import time
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest


DSN = os.getenv("E2E_READER_DSN")
BACKTEST_RUN = os.getenv("OUTAGE_BACKTEST_RUN_ID")
SIGNAL_RUN = os.getenv("OUTAGE_SIGNAL_RUN_ID")
pytestmark = pytest.mark.skipif(
    not (DSN and BACKTEST_RUN and SIGNAL_RUN),
    reason="requires disposable published run IDs and the evaluation reader DSN",
)


def submit(client, operation, payload):
    response = client.post(
        f"/v1/{operation}",
        json={
            "request_id": str(uuid4()),
            "idempotency_key": str(uuid4()),
            "payload": payload,
        },
    )
    assert response.status_code in (200, 202), response.text
    run_id = response.json()["run_id"]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = client.get(f"/v1/runs/{run_id}").json()
        if state["status"] in ("succeeded", "failed"):
            assert state["status"] == "succeeded", state
            return UUID(state["result_ids"]["evaluation_run_id"])
        time.sleep(0.05)
    pytest.fail(f"evaluation did not become terminal: {run_id}")


def test_s4_evaluates_after_s1_s2_s3_http_stop():
    for port in (8001, 8002, 8003):
        with httpx.Client(timeout=1, trust_env=False) as client:
            with pytest.raises(httpx.TransportError):
                client.get(f"http://127.0.0.1:{port}/health/live")

    with httpx.Client(
        base_url="http://127.0.0.1:8004", timeout=15, trust_env=False
    ) as client:
        assert client.get("/health/ready").status_code == 200
        pack_b = submit(
            client,
            "backtest-evaluations",
            {"backtest_run_id": BACKTEST_RUN, "metric_set_version": "metrics-1"},
        )
        pack_c = submit(
            client,
            "forward-evaluations",
            {
                "signal_run_id": SIGNAL_RUN,
                "metric_set_version": "metrics-1",
                "start_date": "2024-07-01",
                "end_date": "2024-07-03",
                "horizons": [1, 2],
                "baseline": False,
            },
        )

    with psycopg.connect(DSN) as conn:
        rows = conn.execute(
            """SELECT evaluation_run_id,pack,input_run_id
               FROM evaluation_read.runs_v1
               WHERE evaluation_run_id=ANY(%s)""",
            ([pack_b, pack_c],),
        ).fetchall()
        assert {(row[0], row[1], row[2]) for row in rows} == {
            (pack_b, "B", UUID(BACKTEST_RUN)),
            (pack_c, "C", UUID(SIGNAL_RUN)),
        }
        assert all(
            conn.execute(
                "SELECT count(*) FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s",
                (run_id,),
            ).fetchone()[0]
            > 0
            for run_id in (pack_b, pack_c)
        )
