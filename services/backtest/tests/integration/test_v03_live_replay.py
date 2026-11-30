"""Opt-in disposable-stack checks using real S1/S2 publications and S3 worker.

No upstream HTTP or private schema access here; lead supplies fixture IDs and
controls process outage/termination. No fixture writes through the consumer.
"""
import json
import os
import time
from decimal import Decimal as D
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import pytest

from backtest.adapters.postgres import db

pytestmark = pytest.mark.skipif(not os.getenv("BACKTEST_DATABASE_URL"), reason="requires runtime DB and disposable integrated stack")
URL = os.getenv("BACKTEST_URL", "http://127.0.0.1:8003").rstrip("/")


def setting(name):
    value = os.getenv(name)
    if not value:
        pytest.skip(f"integration lead must provide {name}")
    return value


def request(path, payload=None):
    req = Request(URL + path, data=None if payload is None else json.dumps(payload).encode(),
                  headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        return exc.code, json.load(exc)


def submit(payload, key=None):
    envelope = dict(request_id=str(uuid4()), idempotency_key=key or str(uuid4()), payload=payload)
    status, state = request("/v1/backtests", envelope)
    assert status in (200, 202), state
    return envelope, state


def terminal(run_id):
    until = time.monotonic() + 60
    while time.monotonic() < until:
        status, state = request(f"/v1/runs/{run_id}")
        assert status == 200, state
        if state["status"] in ("succeeded", "failed"):
            return state
        time.sleep(0.1)
    pytest.fail(f"job did not become terminal: {run_id}")


# Fixed column lists, no private reads. Compare semantic rows and validate ID
# relationships separately, since replay intentionally uses a different run ID.
PROJECTIONS = {
    "instrument_results": ("instrument_id,status,reason,initial_cash,final_equity,open_quantity,realised_pnl,unrealised_pnl,trade_count,warnings,price_basis", "instrument_id"),
    "orders": ("instrument_id,order_id,decision_session,side,quantity,status,reason,target_session,triggers", "instrument_id,decision_session,side"),
    "fills": ("instrument_id,fill_id,order_id,fill_session,side,quantity,price,fee", "instrument_id,fill_session,side"),
    "trades": ("instrument_id,trade_id,entry_fill_id,exit_fill_id,entry_session,exit_session,net_pnl,holding_sessions,exit_reason", "instrument_id,entry_session,exit_session"),
    "equity": ("instrument_id,session_date,cash,quantity,mark_price,market_value,equity", "instrument_id,session_date"),
}


def snapshot(conn, run):
    return {view: conn.execute(f"SELECT {cols} FROM backtest_read.{view}_v1 WHERE backtest_run_id=%s ORDER BY {order}",
        (run,)).fetchall() for view, (cols, order) in PROJECTIONS.items()}


def normalized(snap):
    order_ids = {r["order_id"]: i for i, r in enumerate(snap["orders"])}
    fill_ids = {r["fill_id"]: i for i, r in enumerate(snap["fills"])}
    results = {}
    for view, rows in snap.items():
        results[view] = []
        for row in rows:
            item = dict(row)
            for key, lookup in (("order_id", order_ids), ("fill_id", fill_ids), ("entry_fill_id", fill_ids), ("exit_fill_id", fill_ids)):
                if key in item:
                    item[key] = lookup[item[key]]
            item.pop("trade_id", None)
            results[view].append(item)
    return results


def manifest(conn, run):
    return conn.execute("SELECT signal_run_id,market_revision,start_date,end_date,execution_config,execution_semantics,backend_version "
        "FROM backtest_read.runs_v1 WHERE backtest_run_id=%s", (run,)).fetchone()


def payload_from(man):
    return dict(signal_run_id=str(man["signal_run_id"]), market_revision=man["market_revision"],
                start_date=man["start_date"].isoformat(), end_date=man["end_date"].isoformat(), execution=man["execution_config"])


def test_actual_golden_old_revision_replays_after_correction_with_upstream_offline():
    old = UUID(setting("BACKTEST_V03_GOLDEN_RUN_ID"))
    new_revision = int(setting("BACKTEST_V03_CORRECTED_REVISION"))
    assert setting("BACKTEST_V03_UPSTREAM_STOPPED") == "1", "lead must stop S1/S2 HTTP processes first"
    assert request("/health/ready")[0] == 200
    with db() as conn:
        man = manifest(conn, old)
        assert man and man["execution_semantics"] == "hypothetical-1" and man["backend_version"] == "0.6.5"
        assert new_revision > man["market_revision"]
        original = snapshot(conn, old)
        assert len(original["instrument_results"]) == 1
        r = original["instrument_results"][0]
        assert (r["initial_cash"], r["final_equity"], r["realised_pnl"], r["open_quantity"], r["trade_count"]) == (D(1000), D(1020), D(20), 0, 1)
        assert [(x["side"], x["quantity"], x["price"]) for x in original["fills"]] == [("buy", 10, D(11)), ("sell", 10, D(13))]
        assert [x["equity"] for x in original["equity"]] == [D(1000), D(1010), D(1020)]
        def close_at(revision):
            return conn.execute("SELECT close FROM market_read.daily_ohlcv_v1 WHERE instrument_id=%s AND session_date='2024-07-02' "
                "AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev)", (r["instrument_id"], revision, revision)).fetchone()["close"]
        assert close_at(man["market_revision"]) == D(12) and close_at(new_revision) == D(11)
        assert conn.execute("SELECT revision FROM market_read.published_datasets_v1 WHERE revision=%s", (new_revision,)).fetchone()
    envelope, new = submit(payload_from(man))
    state = terminal(new["run_id"])
    assert state["status"] == "succeeded", state
    assert new["run_id"] != str(old)
    status, replay = request("/v1/backtests", envelope)
    assert status == 200 and replay["run_id"] == new["run_id"]
    with db() as conn:
        assert manifest(conn, old) == man and snapshot(conn, old) == original
        assert manifest(conn, UUID(new["run_id"])) == man
        assert normalized(snapshot(conn, UUID(new["run_id"]))) == normalized(original)
    status, error = request("/v1/backtests", dict(request_id=str(uuid4()), idempotency_key=str(uuid4()),
        payload=dict(payload_from(man), market_revision=new_revision)))
    assert status == 409 and error["code"] == "REVISION_MISMATCH"


def test_abandoned_job_hidden_same_key_failed_new_key_retry():
    abandoned = UUID(setting("BACKTEST_V03_ABANDONED_RUN_ID"))
    key = setting("BACKTEST_V03_ABANDONED_KEY")
    # Lead must terminate worker after staging and before publication, restart it,
    # and supply the original GOLD payload. No failure injection in production.
    payload = json.loads(setting("BACKTEST_V03_ABANDONED_PAYLOAD"))
    state = terminal(str(abandoned))
    assert state["status"] == "failed" and state["error"]["code"] == "WORKER_LOST"
    with db() as conn:
        assert manifest(conn, abandoned) is None
        assert all(not rows for rows in snapshot(conn, abandoned).values())
    _, replay = submit(payload, key)
    assert replay["run_id"] == str(abandoned) and replay["status"] == "failed"
    _, retry = submit(payload)
    assert retry["run_id"] != str(abandoned)
    assert terminal(retry["run_id"])["status"] == "succeeded"
    with db() as conn:
        assert manifest(conn, abandoned) is None
        assert all(not rows for rows in snapshot(conn, abandoned).values())


def test_explorer2_actual_published_mixed_universe():
    """Lead publishes the documented synthetic fixture through producer owners."""
    from backtest.adapters.market_signal_sql import MarketSignalReader
    from backtest.domain.execution import Payload

    fixture = json.loads(setting("BACKTEST_V03_EXPLORER2_FIXTURE"))
    ids = fixture["ids"]
    expected = dict(unknown_coverage="ACTION_COVERAGE_UNKNOWN", unverified_basis="UNSUPPORTED_PRICE_BASIS",
                    split="CORPORATE_ACTION", dividend="CORPORATE_ACTION", gap="MISSING_SESSION", zero="ZERO_VOLUME_UNSUPPORTED")
    assert set(ids) == {"clean", "adjusted", *expected} and len(set(ids.values())) == len(ids)
    payload = dict(signal_run_id=fixture["signal_run_id"], market_revision=fixture["market_revision"],
                   start_date="2024-07-01", end_date="2024-07-03",
                   execution=dict(initial_cash="1000", quantity=10, use_exit_signal=True))
    p = Payload.model_validate(payload)
    with db() as conn:
        reader = MarketSignalReader(conn)
        m = reader.admit(p)
        assert m["signal"]["semantics_version"] == "explorer-2"
        assert set(m["universe"]) == set(ids.values())
        batches = {instrument: (data, error) for instrument, data, error in reader.batches(p, m)}
        for label, code in expected.items():
            data, error = batches[ids[label]]
            assert data is None and error.code == code
        for label in ("clean", "adjusted"):
            data, error = batches[ids[label]]
            assert error is None and data[1] == [True, None, False] and data[2] == [False, True, False]
        assert {"FICTITIOUS_VENDOR_PRICE_UNITS", "RETROSPECTIVE_ADJUSTMENT"} <= set(batches[ids["adjusted"]][0][3])
    _, job = submit(payload)
    state = terminal(job["run_id"])
    assert state["status"] == "succeeded", state
    assert state["summary"]["partial"] is True and state["summary"]["succeeded"] == 2
    assert state["summary"]["unavailable"] == len(expected)
    with db() as conn:
        rows = snapshot(conn, UUID(job["run_id"]))
        results = {r["instrument_id"]: r for r in rows["instrument_results"]}
        assert set(results) == set(ids.values())
        for label, code in expected.items():
            r = results[ids[label]]
            assert r["status"] == "unavailable" and r["reason"] == code and r["final_equity"] is None
            assert all(not any(x["instrument_id"] == ids[label] for x in rows[view])
                       for view in ("orders", "fills", "trades", "equity"))
        for label in ("clean", "adjusted"):
            r = results[ids[label]]
            assert r["status"] == "succeeded" and r["realised_pnl"] == D(20) and r["final_equity"] == D(1020)
            assert sum(x["instrument_id"] == ids[label] for x in rows["equity"]) == 3


def test_runtime_no_upstream_mutation_or_schema_creation():
    with db() as conn:
        for schema in ("market_private", "signal_private", "market_read", "signal_read", "public"):
            row = conn.execute("SELECT has_schema_privilege(current_user,%s,'CREATE') AS can_create, "
                               "has_schema_privilege(current_user,%s,'USAGE') AS can_use", (schema, schema)).fetchone()
            assert not row["can_create"]
            if schema.endswith("_private"):
                assert not row["can_use"]
        for view in ("market_read.daily_ohlcv_v1", "market_read.coverage_v1", "signal_read.signals_v1", "signal_read.signal_runs_v1"):
            for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "TRIGGER"):
                assert not conn.execute("SELECT has_table_privilege(current_user,%s,%s) AS allowed", (view, privilege)).fetchone()["allowed"]
