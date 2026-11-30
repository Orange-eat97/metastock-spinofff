"""Real S1 API, worker, publication, replay, and role checks.

Run only against the isolated integrated QA database and live S1 service.
"""
import os
import time
from uuid import uuid4

import httpx
import psycopg
import pytest


DSN = os.getenv("MARKET_TEST_DSN")
COORDINATOR_DSN = os.getenv("COORDINATOR_TEST_DSN")
BASE = os.getenv("MARKET_TEST_URL", "http://127.0.0.1:8001")
pytestmark = pytest.mark.skipif(
    not DSN or not COORDINATOR_DSN,
    reason="requires the isolated integrated PostgreSQL stack",
)


def submit(client, operation, payload, key=None, *, expect="succeeded"):
    body = {
        "request_id": str(uuid4()),
        "idempotency_key": key or str(uuid4()),
        "payload": payload,
    }
    response = client.post(f"/v1/{operation}", json=body)
    assert response.status_code in (200, 202), response.text
    run_id = response.json()["run_id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        state = client.get(f"/v1/runs/{run_id}").json()
        if state["status"] in ("succeeded", "failed"):
            assert state["status"] == expect, state
            return body, state
        time.sleep(0.05)
    pytest.fail(f"market job timed out: {run_id}")


def head(client):
    response = client.get("/v1/datasets/head")
    return None if response.status_code == 404 else response.raise_for_status() or response.json()


def test_fixture_publication_replay_and_permissions():
    with httpx.Client(base_url=BASE, timeout=10, trust_env=False) as client:
        assert client.get("/health/ready").status_code == 200
        current = client.get("/v1/datasets/head")
        parent = None if current.status_code == 404 else current.json()["revision"]
        gold_existed = False
        if parent is not None:
            existing = client.get("/v1/instruments", params={"revision": parent, "ticker": "GOLD"})
            assert existing.status_code == 200
            gold_existed = len(existing.json()["items"]) == 1
        payload = {
            "provider": "fixture",
            "tickers": ["GOLD"],
            "start_date": "2024-07-01",
            "end_date": "2024-07-03",
            "mode": "backfill",
        }
        key = str(uuid4())
        envelope, ingest = submit(client, "ingestions", payload, key)
        replay = client.post("/v1/ingestions", json=envelope)
        assert replay.status_code == 200
        assert replay.json()["run_id"] == ingest["run_id"]
        conflict = {**envelope, "payload": {**payload, "tickers": ["SILVER"]}}
        assert client.post("/v1/ingestions", json=conflict).status_code == 409

        _, publication = submit(
            client,
            "publications",
            {
                "ingest_run_ids": [ingest["result_ids"]["ingest_run_id"]],
                "expected_parent_revision": parent,
                "allow_partial": False,
            },
        )
        revision = publication["result_ids"]["market_revision"]
        assert revision == (parent if gold_existed else (parent or 0) + 1)

        _, duplicate_ingest = submit(client, "ingestions", payload)
        _, duplicate_publication = submit(
            client,
            "publications",
            {
                "ingest_run_ids": [duplicate_ingest["result_ids"]["ingest_run_id"]],
                "expected_parent_revision": revision,
                "allow_partial": False,
            },
        )
        assert duplicate_publication["result_ids"]["market_revision"] == revision

        _, stale = submit(
            client,
            "publications",
            {
                "ingest_run_ids": [duplicate_ingest["result_ids"]["ingest_run_id"]],
                "expected_parent_revision": None,
                "allow_partial": False,
            },
            expect="failed",
        )
        assert stale["error"]["code"] == "STALE_PARENT"

    with psycopg.connect(DSN, autocommit=True) as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == "market_runtime"
        assert not conn.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname=current_user"
        ).fetchone()[0]
        instrument_id = conn.execute(
            "SELECT instrument_id FROM market_read.instruments_v1 WHERE ticker='GOLD'"
        ).fetchone()[0]
        assert conn.execute(
            "SELECT count(*) FROM market_read.daily_ohlcv_v1 WHERE instrument_id=%s AND valid_to_rev IS NULL",
            (instrument_id,),
        ).fetchone()[0] == 3
        assert conn.execute(
            "SELECT count(*) FROM market_private.bar_revisions WHERE instrument_id=%s",
            (instrument_id,),
        ).fetchone()[0] == 3
        assert not conn.execute(
            "SELECT has_table_privilege(current_user,'market_private.bar_revisions','DELETE')"
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM market_private.bar_revisions WHERE false")

    with psycopg.connect(COORDINATOR_DSN, autocommit=True) as coordinator:
        assert coordinator.execute(
            "SELECT count(*) FROM market_read.published_datasets_v1"
        ).fetchone()[0] >= 1
        assert coordinator.execute(
            "SELECT count(*) FROM market_read.instruments_v1"
        ).fetchone()[0] >= 1
        assert coordinator.execute(
            "SELECT count(*) FROM market_read.sessions_v1"
        ).fetchone()[0] >= 3
        assert not coordinator.execute(
            "SELECT has_table_privilege(current_user,'market_read.daily_ohlcv_v1','SELECT')"
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            coordinator.execute("SELECT * FROM market_read.daily_ohlcv_v1 LIMIT 1")

