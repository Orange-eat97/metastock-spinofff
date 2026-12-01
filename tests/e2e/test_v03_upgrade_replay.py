"""Replay a physically persisted v0.2 Explorer 1 strategy after v0.3 upgrade."""

import os
import time
from uuid import uuid4

import httpx
import psycopg
import pytest


DSN = os.getenv("E2E_READER_DSN")
pytestmark = pytest.mark.skipif(
    not (DSN and os.getenv("V03_UPGRADE_REPLAY") == "1"),
    reason="requires a cloned accepted v0.2 volume upgraded in place",
)


def test_persisted_explorer1_strategy_replays_after_upgrade():
    with psycopg.connect(DSN) as conn:
        old = conn.execute(
            """SELECT r.signal_run_id,r.strategy_version_id,r.market_revision,
                      r.universe,r.start_date,r.end_date,r.diagnostics,
                      r.implementation_version,r.semantics_version
               FROM signal_read.signal_runs_v1 r
               JOIN signal_read.strategy_versions_v1 s USING(strategy_version_id)
               WHERE r.semantics_version='explorer-1'
               ORDER BY s.created_at,r.signal_run_id LIMIT 1"""
        ).fetchone()
        assert old is not None, "accepted v0.2 volume has no Explorer 1 signal run"
        original = conn.execute(
            """SELECT instrument_id,session_date,entry_signal,exit_signal,
                      data_status,reason,outputs
               FROM signal_read.signals_v1 WHERE signal_run_id=%s
               ORDER BY instrument_id,session_date""",
            (old[0],),
        ).fetchall()
        assert original

    payload = {
        "strategy_version_id": str(old[1]),
        "market_revision": old[2],
        "instrument_ids": old[3],
        "start_date": old[4].isoformat(),
        "end_date": old[5].isoformat(),
        "diagnostics": old[6],
    }
    envelope = {
        "request_id": str(uuid4()),
        "idempotency_key": str(uuid4()),
        "payload": payload,
    }
    with httpx.Client(
        base_url="http://127.0.0.1:8002", timeout=15, trust_env=False
    ) as client:
        response = client.post("/v1/signals", json=envelope)
        assert response.status_code in (200, 202), response.text
        run_id = response.json()["run_id"]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            state = client.get(f"/v1/runs/{run_id}").json()
            if state["status"] in ("succeeded", "failed"):
                assert state["status"] == "succeeded", state
                new_run = state["result_ids"]["signal_run_id"]
                break
            time.sleep(0.05)
        else:
            pytest.fail(f"upgraded Explorer 1 replay timed out: {run_id}")

    with psycopg.connect(DSN) as conn:
        replay = conn.execute(
            """SELECT instrument_id,session_date,entry_signal,exit_signal,
                      data_status,reason,outputs
               FROM signal_read.signals_v1 WHERE signal_run_id=%s
               ORDER BY instrument_id,session_date""",
            (new_run,),
        ).fetchall()
        manifest = conn.execute(
            """SELECT strategy_version_id,market_revision,semantics_version
               FROM signal_read.signal_runs_v1 WHERE signal_run_id=%s""",
            (new_run,),
        ).fetchone()
    assert replay == original
    assert manifest == (old[1], old[2], "explorer-1")
