"""Live S4 process-loss recovery after private staging and before publication."""

import json
import os
import time
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest


DSN = os.getenv("EVALUATION_DATABASE_URL")
RUN_ID = os.getenv("EVALUATION_V03_ABANDONED_RUN_ID")
KEY = os.getenv("EVALUATION_V03_ABANDONED_KEY")
PAYLOAD = os.getenv("EVALUATION_V03_ABANDONED_PAYLOAD")
pytestmark = pytest.mark.skipif(
    not (DSN and RUN_ID and KEY and PAYLOAD),
    reason="requires externally killed disposable S4 process fixture",
)


def state(client, run_id):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        current = client.get(f"/v1/runs/{run_id}").json()
        if current["status"] in ("succeeded", "failed"):
            return current
        time.sleep(0.05)
    pytest.fail(f"evaluation did not become terminal: {run_id}")


def submit(client, payload, key):
    response = client.post(
        "/v1/forward-evaluations",
        json={
            "request_id": str(uuid4()),
            "idempotency_key": key,
            "payload": payload,
        },
    )
    assert response.status_code in (200, 202), response.text
    return response.json()


def test_killed_s4_job_hidden_same_key_failed_new_key_succeeds():
    payload = json.loads(PAYLOAD)
    abandoned = UUID(RUN_ID)
    with httpx.Client(
        base_url="http://127.0.0.1:8004", timeout=15, trust_env=False
    ) as client:
        lost = state(client, RUN_ID)
        assert lost["status"] == "failed"
        assert lost["error"]["code"] == "WORKER_LOST"
        replay = submit(client, payload, KEY)
        assert replay["run_id"] == RUN_ID and replay["status"] == "failed"
        retry = submit(client, payload, str(uuid4()))
        assert retry["run_id"] != RUN_ID
        succeeded = state(client, retry["run_id"])
        assert succeeded["status"] == "succeeded", succeeded

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT count(*) FROM evaluation_read.runs_v1 WHERE evaluation_run_id=%s",
            (abandoned,),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s",
            (abandoned,),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM evaluation_read.forward_events_v1 WHERE evaluation_run_id=%s",
            (abandoned,),
        ).fetchone()[0] == 0
        new_run = UUID(succeeded["result_ids"]["evaluation_run_id"])
        assert conn.execute(
            "SELECT count(*) FROM evaluation_read.runs_v1 WHERE evaluation_run_id=%s",
            (new_run,),
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT count(*) FROM evaluation_read.metrics_v1 WHERE evaluation_run_id=%s",
            (new_run,),
        ).fetchone()[0] > 0
