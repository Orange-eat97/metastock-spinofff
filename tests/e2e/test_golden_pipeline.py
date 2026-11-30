"""Actual S1 -> S2 -> S3 -> S4 offline golden acceptance."""
from decimal import Decimal
import os
import time
from uuid import uuid4

import httpx
import psycopg
import pytest


URLS = {
    "market": os.getenv("MARKET_URL", "http://127.0.0.1:8001"),
    "signal": os.getenv("SIGNAL_URL", "http://127.0.0.1:8002"),
    "backtest": os.getenv("BACKTEST_URL", "http://127.0.0.1:8003"),
    "evaluation": os.getenv("EVALUATION_URL", "http://127.0.0.1:8004"),
}
DSN = os.getenv("E2E_READER_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="requires integrated QA reader DSN")


def submit(client, operation, payload, key=None):
    body = {
        "request_id": str(uuid4()),
        "idempotency_key": key or str(uuid4()),
        "payload": payload,
    }
    response = client.post(f"/v1/{operation}", json=body)
    assert response.status_code in (200, 202), response.text
    run_id = response.json()["run_id"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        state = client.get(f"/v1/runs/{run_id}").json()
        if state["status"] in ("succeeded", "failed"):
            assert state["status"] == "succeeded", state
            return body, state
        time.sleep(0.05)
    pytest.fail(f"job timed out: {run_id}")


def metric(conn, run_id, name, horizon=0, scope="universe"):
    row = conn.execute(
        "SELECT value,status,reason FROM evaluation_read.metrics_v1 "
        "WHERE evaluation_run_id=%s AND metric_name=%s AND horizon_sessions=%s AND scope_key=%s",
        (run_id, name, horizon, scope),
    ).fetchone()
    assert row is not None, (run_id, name, horizon, scope)
    return row


def test_actual_golden_pipeline():
    clients = {
        name: httpx.Client(base_url=url, timeout=10, trust_env=False)
        for name, url in URLS.items()
    }
    try:
        for client in clients.values():
            assert client.get("/health/ready").status_code == 200

        head = clients["market"].get("/v1/datasets/head")
        parent = None if head.status_code == 404 else head.json()["revision"]
        _, ingest = submit(
            clients["market"],
            "ingestions",
            {
                "provider": "fixture", "tickers": ["GOLD"],
                "start_date": "2024-07-01", "end_date": "2024-07-03",
                "mode": "backfill",
            },
        )
        _, publication = submit(
            clients["market"],
            "publications",
            {
                "ingest_run_ids": [ingest["result_ids"]["ingest_run_id"]],
                "expected_parent_revision": parent,
                "allow_partial": False,
            },
        )
        revision = publication["result_ids"]["market_revision"]
        instruments = clients["market"].get(
            "/v1/instruments", params={"revision": revision, "ticker": "GOLD"}
        ).json()["items"]
        assert len(instruments) == 1
        instrument_id = instruments[0]["instrument_id"]

        strategy = {
            "name": "golden-entry-exit",
            "semantics_version": "explorer-1",
            "entry": {"call": "eq", "args": [{"field": "close"}, {"literal": 10}]},
            "exit": {"call": "eq", "args": [{"field": "close"}, {"literal": 12}]},
            "outputs": {"close": {"field": "close"}},
        }
        _, registered = submit(clients["signal"], "strategies", strategy)
        strategy_version = registered["result_ids"]["strategy_version_id"]
        _, signals = submit(
            clients["signal"],
            "signals",
            {
                "strategy_version_id": strategy_version,
                "market_revision": revision,
                "instrument_ids": [instrument_id],
                "start_date": "2024-07-01", "end_date": "2024-07-03",
                "diagnostics": True,
            },
        )
        signal_run = signals["result_ids"]["signal_run_id"]
        _, screening = submit(
            clients["signal"],
            "screenings",
            {"signal_run_id": signal_run, "as_of": "2024-07-01"},
        )
        screening_run = screening["result_ids"]["screening_run_id"]

        _, backtest = submit(
            clients["backtest"],
            "backtests",
            {
                "signal_run_id": signal_run,
                "market_revision": revision,
                "start_date": "2024-07-01", "end_date": "2024-07-03",
                "execution": {
                    "mode": "independent_long", "initial_cash": "1000",
                    "quantity": 10, "target_return": "0.20",
                    "use_exit_signal": True, "max_holding_sessions": None,
                    "commission_fixed": "0", "commission_rate": "0",
                    "slippage_bps": "0", "fill_policy": "next_session_open",
                    "end_policy": "mark_to_market",
                },
            },
        )
        backtest_run = backtest["result_ids"]["backtest_run_id"]

        _, pack_a = submit(
            clients["evaluation"], "screening-evaluations",
            {"screening_run_id": screening_run, "metric_set_version": "metrics-1"},
        )
        _, pack_b = submit(
            clients["evaluation"], "backtest-evaluations",
            {"backtest_run_id": backtest_run, "metric_set_version": "metrics-1"},
        )
        _, pack_c = submit(
            clients["evaluation"], "forward-evaluations",
            {
                "signal_run_id": signal_run, "metric_set_version": "metrics-1",
                "start_date": "2024-07-01", "end_date": "2024-07-03",
                "horizons": [1, 2], "baseline": False,
            },
        )

        with psycopg.connect(DSN) as conn:
            bars = conn.execute(
                "SELECT session_date,open,high,low,close,volume FROM market_read.daily_ohlcv_v1 "
                "WHERE instrument_id=%s AND valid_from_rev<=%s AND (valid_to_rev IS NULL OR %s<valid_to_rev) ORDER BY session_date",
                (instrument_id, revision, revision),
            ).fetchall()
            assert len(bars) == 3
            assert [(r[1], r[4]) for r in bars] == [
                (Decimal("10"), Decimal("10")),
                (Decimal("11"), Decimal("12")),
                (Decimal("13"), Decimal("13")),
            ]
            decisions = conn.execute(
                "SELECT session_date,entry_signal,exit_signal FROM signal_read.signals_v1 "
                "WHERE signal_run_id=%s ORDER BY session_date", (signal_run,),
            ).fetchall()
            assert [(r[1], r[2]) for r in decisions] == [
                (True, False), (False, True), (False, False)
            ]
            assert conn.execute(
                "SELECT status FROM signal_read.screening_results_v1 WHERE screening_run_id=%s",
                (screening_run,),
            ).fetchone()[0] == "passed"

            result = conn.execute(
                "SELECT initial_cash,final_equity,realised_pnl,unrealised_pnl,trade_count,open_quantity "
                "FROM backtest_read.instrument_results_v1 WHERE backtest_run_id=%s",
                (backtest_run,),
            ).fetchone()
            assert result == (
                Decimal("1000.000000000000"), Decimal("1020.000000000000"),
                Decimal("20.000000000000"), Decimal("0E-12"), 1, 0,
            )
            equity = conn.execute(
                "SELECT session_date,cash,quantity,equity FROM backtest_read.equity_v1 "
                "WHERE backtest_run_id=%s ORDER BY session_date", (backtest_run,),
            ).fetchall()
            assert [(r[1], r[2], r[3]) for r in equity] == [
                (Decimal("1000.000000000000"), 0, Decimal("1000.000000000000")),
                (Decimal("890.000000000000"), 10, Decimal("1010.000000000000")),
                (Decimal("1020.000000000000"), 0, Decimal("1020.000000000000")),
            ]

            aid = pack_a["result_ids"]["evaluation_run_id"]
            assert metric(conn, aid, "requested_count")[0] == pytest.approx(1)
            assert metric(conn, aid, "passed_count")[0] == pytest.approx(1)
            assert metric(conn, aid, "coverage")[0] == pytest.approx(1)
            assert metric(conn, aid, "match_rate")[0] == pytest.approx(1)

            bid = pack_b["result_ids"]["evaluation_run_id"]
            scope = f"instrument:{instrument_id}"
            assert metric(conn, bid, "total_return", scope=scope)[0] == pytest.approx(0.02)
            assert metric(conn, bid, "total_pnl", scope=scope)[0] == pytest.approx(20)
            assert metric(conn, bid, "closed_trade_count", scope=scope)[0] == pytest.approx(1)
            assert metric(conn, bid, "max_drawdown", scope=scope)[0] == pytest.approx(0)
            assert metric(conn, bid, "win_rate", scope=scope)[0] == pytest.approx(1)
            profit = metric(conn, bid, "profit_factor", scope=scope)
            assert profit[0] is None and profit[1:] == ("undefined", "no_losses")
            assert metric(conn, bid, "open_position_count", scope=scope)[0] == pytest.approx(0)

            cid = pack_c["result_ids"]["evaluation_run_id"]
            assert metric(conn, cid, "event_count", 1)[0] == pytest.approx(1)
            assert metric(conn, cid, "mean", 1)[0] == pytest.approx(12 / 11 - 1)
            assert metric(conn, cid, "mean_mfe", 1)[0] == pytest.approx(12 / 11 - 1)
            assert metric(conn, cid, "mean_mae", 1)[0] == pytest.approx(10 / 11 - 1)
            assert metric(conn, cid, "mean", 2)[0] == pytest.approx(13 / 11 - 1)
            assert metric(conn, cid, "mean_mfe", 2)[0] == pytest.approx(13 / 11 - 1)
            assert metric(conn, cid, "mean_mae", 2)[0] == pytest.approx(10 / 11 - 1)
    finally:
        for client in clients.values():
            client.close()

